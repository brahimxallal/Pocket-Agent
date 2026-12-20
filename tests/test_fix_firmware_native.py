"""Native C++ regression tests for ESP32 capture/HID/wire firmware fixes.

All tests compile real production firmware headers/functions with `g++ -std=c++11 -Wall -Wextra -Werror`
against synthetic stubs only. Never touches hardware, real credentials, or private headers.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
CAPTURE_SRC = ROOT / "firmware" / "esp32s3_capture" / "src"
HID_SRC = ROOT / "firmware" / "esp32s3_hid" / "src"
HID_INC = ROOT / "firmware" / "esp32s3_hid" / "include"
WIRE_INC = ROOT / "firmware" / "wireless_common"
CONFORMANCE = ROOT / "tests" / "conformance"


def _compiler() -> str:
    compiler = shutil.which("g++")
    assert compiler is not None, "Native C++ compiler (g++) required"
    return compiler


def _build_and_run(
    tmp_path: Path,
    name: str,
    source: str,
    *,
    includes: list[Path] | None = None,
    flags: list[str] | None = None,
) -> subprocess.CompletedProcess[str]:
    cpp = tmp_path / f"{name}.cpp"
    exe = tmp_path / f"{name}.exe"
    cpp.write_text(source, encoding="utf-8")
    cmd = [_compiler(), "-std=c++11", "-Wall", "-Wextra", "-Werror"]
    if flags:
        cmd.extend(flags)
    for inc in includes or []:
        cmd.extend(["-I", str(inc)])
    cmd.extend([str(cpp), "-o", str(exe)])
    built = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, f"Compile failed for {name}:\n{built.stderr}"
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=15)
    assert ran.returncode == 0, f"Run failed for {name}:\nSTDOUT:\n{ran.stdout}\nSTDERR:\n{ran.stderr}"
    return ran


def _extract_braced(source: str, marker: str) -> str:
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        ch = source[end]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        end += 1
    return source[start:end]


def test_c5_netsetup_ap_dual_stack_subnet_csrf_and_wipe(tmp_path: Path) -> None:
    """C5/MED-10: real netsetup.cpp ap_request/CSRF/form_body/save/forget with AF_INET, AF_INET6-mapped, weak-host."""
    source = (CAPTURE_SRC / "netsetup.cpp").read_text(encoding="utf-8")
    extracted = "\n".join(
        _extract_braced(source, marker)
        for marker in (
            "static bool sockaddr_ipv4(",
            "static bool ap_request(",
            "static bool ap_post_origin_ok(",
            "static esp_err_t reply_error(",
            "static bool form_body(",
            "static esp_err_t redirect(",
            "static esp_err_t save_handler(httpd_req_t *req) {",
            "static esp_err_t forget_handler(httpd_req_t *req) {",
        )
    )
    # Compile at -O2 so GCC dead-store elimination would remove a plain memset.
    harness = r'''
#include "netplan.h"
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

using esp_err_t = int;
constexpr int ESP_OK = 0;
constexpr int ESP_FAIL = -1;
constexpr int ESP_ERR_NOT_FOUND = 0x105;
constexpr int ESP_ERR_HTTPD_RESULT_TRUNC = 0x8001;
constexpr int portMAX_DELAY = 0;
constexpr int AF_INET = 2;
constexpr int AF_INET6 = 10;
using socklen_t = unsigned int;

struct in_addr { uint32_t s_addr; };
struct sockaddr { unsigned short sa_family; char sa_data[14]; };
struct sockaddr_in { unsigned short sin_family; uint16_t sin_port; in_addr sin_addr; char sin_zero[8]; };
struct in6_addr { uint8_t s6_addr[16]; };
struct sockaddr_in6 { unsigned short sin6_family; uint16_t sin6_port; uint32_t sin6_flowinfo; in6_addr sin6_addr; uint32_t sin6_scope_id; };
struct sockaddr_storage { unsigned short ss_family; uint8_t pad[62]; };

struct esp_netif_t {};
struct esp_ip4_addr_t { uint32_t addr = 0; };
struct esp_netif_ip_info_t { esp_ip4_addr_t ip, gw, netmask; };

struct httpd_req_t {
    int sockfd = 7;
    int content_len = 0;
    std::map<std::string, std::string> headers;
    std::string req_body;
    size_t req_pos = 0;
    std::string resp_status = "200 OK";
    std::string resp_body;
    std::map<std::string, std::string> resp_headers;
};

static esp_netif_t fake_ap_obj;
static esp_netif_t *access_point = &fake_ap_obj;
static std::atomic<bool> ap_online(true);
static std::atomic<unsigned> published_count(0);
static int mutex = 1;
static netplan::Networks networks;
static netplan::Plan plan(0, true, 0, true);
static const char *WK_SSID = "CompiledNet";
static bool store_ok = true;
static uint64_t fake_ms = 1000;
static esp_netif_ip_info_t fake_ap_info = {};
static sockaddr_storage fake_local = {}, fake_peer = {};
static socklen_t fake_local_len = 0, fake_peer_len = 0;
static int fake_getsock_rc = 0, fake_getpeer_rc = 0;

static uint64_t now_ms() { return fake_ms; }
static bool has_compiled() { return true; }
static bool store_networks(const netplan::Networks &) { return store_ok; }
static void xSemaphoreTake(int, int) {}
static void xSemaphoreGive(int) {}
static int httpd_req_to_sockfd(httpd_req_t *r) { return r->sockfd; }
static esp_err_t esp_netif_get_ip_info(esp_netif_t *, esp_netif_ip_info_t *out) { *out = fake_ap_info; return ESP_OK; }
static int getsockname(int, sockaddr *addr, socklen_t *len) {
    if (fake_getsock_rc != 0) return fake_getsock_rc;
    const socklen_t copy = *len < fake_local_len ? *len : fake_local_len;
    memcpy(addr, &fake_local, copy);
    *len = fake_local_len;
    return 0;
}
static int getpeername(int, sockaddr *addr, socklen_t *len) {
    if (fake_getpeer_rc != 0) return fake_getpeer_rc;
    const socklen_t copy = *len < fake_peer_len ? *len : fake_peer_len;
    memcpy(addr, &fake_peer, copy);
    *len = fake_peer_len;
    return 0;
}
static esp_err_t httpd_req_get_hdr_value_str(httpd_req_t *r, const char *field, char *val, size_t val_size) {
    auto it = r->headers.find(field);
    if (it == r->headers.end()) return ESP_ERR_NOT_FOUND;
    if (it->second.size() >= val_size) return ESP_ERR_HTTPD_RESULT_TRUNC;
    memcpy(val, it->second.c_str(), it->second.size() + 1);
    return ESP_OK;
}
static int httpd_req_recv(httpd_req_t *r, char *buf, size_t len) {
    if (r->req_pos >= r->req_body.size()) return 0;
    const size_t avail = r->req_body.size() - r->req_pos;
    const size_t n = avail < len ? avail : len;
    memcpy(buf, r->req_body.data() + r->req_pos, n);
    r->req_pos += n;
    return int(n);
}
static esp_err_t httpd_resp_set_status(httpd_req_t *r, const char *s) { r->resp_status = s; return ESP_OK; }
static esp_err_t httpd_resp_set_type(httpd_req_t *, const char *) { return ESP_OK; }
static esp_err_t httpd_resp_set_hdr(httpd_req_t *r, const char *k, const char *v) { r->resp_headers[k] = v; return ESP_OK; }
static esp_err_t httpd_resp_sendstr(httpd_req_t *r, const char *s) { r->resp_body = s; return ESP_OK; }

static uint32_t net_ip(uint8_t a, uint8_t b, uint8_t c, uint8_t d) {
    const uint8_t bytes[4] = {a, b, c, d};
    uint32_t out = 0;
    memcpy(&out, bytes, 4);
    return out;
}
static void set_v4(sockaddr_storage &s, socklen_t &len, uint8_t a, uint8_t b, uint8_t c, uint8_t d) {
    memset(&s, 0, sizeof(s));
    sockaddr_in in = {};
    in.sin_family = AF_INET;
    in.sin_addr.s_addr = net_ip(a, b, c, d);
    memcpy(&s, &in, sizeof(in));
    len = sizeof(sockaddr_in);
}
static void set_v6_mapped(sockaddr_storage &s, socklen_t &len, uint8_t a, uint8_t b, uint8_t c, uint8_t d) {
    memset(&s, 0, sizeof(s));
    sockaddr_in6 in6 = {};
    in6.sin6_family = AF_INET6;
    in6.sin6_addr.s6_addr[10] = 0xff;
    in6.sin6_addr.s6_addr[11] = 0xff;
    in6.sin6_addr.s6_addr[12] = a;
    in6.sin6_addr.s6_addr[13] = b;
    in6.sin6_addr.s6_addr[14] = c;
    in6.sin6_addr.s6_addr[15] = d;
    memcpy(&s, &in6, sizeof(in6));
    len = sizeof(sockaddr_in6);
}
static void set_v6_raw(sockaddr_storage &s, socklen_t &len, uint8_t hi0, uint8_t hi1) {
    memset(&s, 0, sizeof(s));
    sockaddr_in6 in6 = {};
    in6.sin6_family = AF_INET6;
    in6.sin6_addr.s6_addr[0] = hi0;
    in6.sin6_addr.s6_addr[1] = hi1;
    in6.sin6_addr.s6_addr[15] = 1;
    memcpy(&s, &in6, sizeof(in6));
    len = sizeof(sockaddr_in6);
}

''' + extracted + r'''

static httpd_req_t make_post(const std::string &body, const std::string &host,
                             const char *origin = nullptr, const char *referer = nullptr,
                             const char *fetch_site = nullptr) {
    httpd_req_t req;
    req.req_body = body;
    req.content_len = int(body.size());
    req.headers["Content-Type"] = "application/x-www-form-urlencoded";
    if (!host.empty()) req.headers["Host"] = host;
    if (origin != nullptr) req.headers["Origin"] = origin;
    if (referer != nullptr) req.headers["Referer"] = referer;
    if (fetch_site != nullptr) req.headers["Sec-Fetch-Site"] = fetch_site;
    return req;
}

int main() {
    fake_ap_info.ip.addr = net_ip(192, 168, 4, 1);
    fake_ap_info.netmask.addr = net_ip(255, 255, 255, 0);
    httpd_req_t req;

    // 1. AF_INET AP local + AP subnet peer -> allowed.
    set_v4(fake_local, fake_local_len, 192, 168, 4, 1);
    set_v4(fake_peer, fake_peer_len, 192, 168, 4, 2);
    CHECK(ap_request(&req));

    // 2. AF_INET6 IPv4-mapped (ESP-IDF 5.5 dual-stack) -> allowed.
    set_v6_mapped(fake_local, fake_local_len, 192, 168, 4, 1);
    set_v6_mapped(fake_peer, fake_peer_len, 192, 168, 4, 42);
    CHECK(ap_request(&req));

    // 3. Mixed AF_INET6-mapped local + AF_INET peer -> allowed.
    set_v6_mapped(fake_local, fake_local_len, 192, 168, 4, 1);
    set_v4(fake_peer, fake_peer_len, 192, 168, 4, 3);
    CHECK(ap_request(&req));

    // 4. Weak-host LAN attack to 192.168.4.1:80 from 192.168.1.50 -> blocked (both v4 and v6-mapped).
    set_v4(fake_local, fake_local_len, 192, 168, 4, 1);
    set_v4(fake_peer, fake_peer_len, 192, 168, 1, 50);
    CHECK(!ap_request(&req));
    set_v6_mapped(fake_local, fake_local_len, 192, 168, 4, 1);
    set_v6_mapped(fake_peer, fake_peer_len, 192, 168, 1, 50);
    CHECK(!ap_request(&req));

    // 5. Wrong local IP (station address) -> blocked even with AP-like peer.
    set_v4(fake_local, fake_local_len, 192, 168, 1, 20);
    set_v4(fake_peer, fake_peer_len, 192, 168, 4, 2);
    CHECK(!ap_request(&req));

    // 6. Native IPv6 (non-IPv4-mapped), zero netmask, zero peer, truncated socklen, ap_online=false -> blocked.
    set_v6_raw(fake_local, fake_local_len, 0xfe, 0x80);
    set_v6_raw(fake_peer, fake_peer_len, 0xfe, 0x80);
    CHECK(!ap_request(&req));
    set_v6_mapped(fake_local, fake_local_len, 192, 168, 4, 1);
    set_v6_mapped(fake_peer, fake_peer_len, 192, 168, 4, 2);
    fake_ap_info.netmask.addr = 0;
    CHECK(!ap_request(&req));
    fake_ap_info.netmask.addr = net_ip(255, 255, 255, 0);
    set_v4(fake_peer, fake_peer_len, 0, 0, 0, 0);
    CHECK(!ap_request(&req));
    set_v4(fake_peer, fake_peer_len, 192, 168, 4, 2);
    fake_local_len = 4;
    CHECK(!ap_request(&req));
    set_v6_mapped(fake_local, fake_local_len, 192, 168, 4, 1);
    ap_online = false;
    CHECK(!ap_request(&req));
    ap_online = true;

    // 7. Host / Origin / Referer / Sec-Fetch-Site CSRF checks on /save and /forget.
    // Valid same-origin POST /save -> 303 See Other.
    auto ok1 = make_post("ssid=HomeWifi&password=secretpass1", "192.168.4.1", "http://192.168.4.1");
    save_handler(&ok1);
    CHECK(ok1.resp_status == "303 See Other" && networks.count == 1);

    // Valid with explicit :80 and uppercase scheme + same-origin Sec-Fetch-Site.
    auto ok2 = make_post("ssid=OfficeWifi&password=secretpass2", "192.168.4.1:80", "HTTP://192.168.4.1:80",
                         "http://192.168.4.1:80/", "same-origin");
    save_handler(&ok2);
    CHECK(ok2.resp_status == "303 See Other" && networks.count == 2);

    // Valid non-browser curl POST (valid Host, no Origin/Referer).
    auto ok3 = make_post("ssid=GuestWifi&password=secretpass3", "192.168.4.1");
    save_handler(&ok3);
    CHECK(ok3.resp_status == "303 See Other" && networks.count == 3);

    // Valid Referer without Origin.
    auto ok4 = make_post("ssid=LabWifi&password=secretpass4", "192.168.4.1", nullptr, "http://192.168.4.1/");
    save_handler(&ok4);
    CHECK(ok4.resp_status == "303 See Other" && networks.count == 4);

    // Foreign Origin / null / empty / prefix spoof / wrong port / overlong / DNS rebind Host -> 403!
    const char *bad_origins[] = {
        "https://evil.example", "http://evil.example", "http://192.168.1.5", "null", "",
        "http://192.168.4.1.evil.com", "http://192.168.4.1:8080", "https://192.168.4.1",
        "http://192.168.4.1/path",
        "http://aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.example",
    };
    for (const char *origin : bad_origins) {
        auto bad = make_post("index=1", "192.168.4.1", origin);
        forget_handler(&bad);
        CHECK(bad.resp_status == "403 Forbidden" && networks.count == 4);
        auto bad_save = make_post("ssid=HomeWifi&password=hackedpass", "192.168.4.1", origin);
        save_handler(&bad_save);
        CHECK(bad_save.resp_status == "403 Forbidden");
    }
    const char *bad_hosts[] = {"", "evil.example", "192.168.4.1:8080", "192.168.4.1.evil.com", "192.168.1.1"};
    for (const char *host : bad_hosts) {
        auto bad = make_post("index=1", host, "http://192.168.4.1");
        forget_handler(&bad);
        CHECK(bad.resp_status == "403 Forbidden" && networks.count == 4);
    }
    // Foreign Referer or cross-site Sec-Fetch-Site -> 403.
    auto bad_ref = make_post("index=1", "192.168.4.1", nullptr, "http://evil.example/");
    forget_handler(&bad_ref);
    CHECK(bad_ref.resp_status == "403 Forbidden" && networks.count == 4);
    auto bad_ref2 = make_post("index=1", "192.168.4.1", nullptr, "http://192.168.4.1.evil.com/");
    forget_handler(&bad_ref2);
    CHECK(bad_ref2.resp_status == "403 Forbidden" && networks.count == 4);
    auto bad_sfs = make_post("index=1", "192.168.4.1", "http://192.168.4.1", nullptr, "cross-site");
    forget_handler(&bad_sfs);
    CHECK(bad_sfs.resp_status == "403 Forbidden" && networks.count == 4);

    // Valid same-origin POST /forget -> 303 See Other.
    auto ok_forget = make_post("index=4", "192.168.4.1", "http://192.168.4.1");
    forget_handler(&ok_forget);
    CHECK(ok_forget.resp_status == "303 See Other" && networks.count == 3);

    // 8. Volatile wipe verification under -O2 (cannot be optimized away).
    char secret[64];
    memcpy(secret, "SuperSecretWifiPassword12345", 29);
    {
        netplan::Wiper guard(secret, sizeof(secret));
        CHECK(secret[0] == 'S');
    }
    volatile const unsigned char *probe = reinterpret_cast<volatile const unsigned char *>(secret);
    for (size_t i = 0; i < sizeof(secret); ++i) CHECK(probe[i] == 0);
    return 0;
}
'''
    _build_and_run(tmp_path, "c5_netsetup", harness, includes=[CAPTURE_SRC], flags=["-O2"])
    # Also verify netsetup.cpp uses volatile Wiper rather than dead-store-able memset for form body/password.
    assert "netplan::Wiper wipe_body(" in source
    assert "netplan::Wiper wipe_password(" in source
    assert "memset(body,0,sizeof(body))" not in source


def test_h26_command_history_release_and_execute_with_history(tmp_path: Path) -> None:
    """H26: ERR_BUSY releases seq slot so retry succeeds once idle; cancel_pending wins over release."""
    main_src = (HID_SRC / "main.cpp").read_text(encoding="utf-8")
    exec_fn = _extract_braced(main_src, "static void execute_with_history(")
    harness = r'''
#include "command_history.h"
#include "stop_preemption.h"
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

using namespace localkvm_protocol;
static std::atomic<bool> g_kill_switch_active(false);
static std::atomic<bool> g_update_mode(false);
static CommandHistory<8> g_history;
static int g_dedup_mux = 0;
constexpr int WL_CONNECTED = 3;
struct FakeWifi { int st = WL_CONNECTED; int status() const { return st; } } WiFi;
static void portENTER_CRITICAL(int *) {}
static void portEXIT_CRITICAL(int *) {}

static const char *fake_result = "OK";
static unsigned exec_calls = 0;
static bool cancel_during_exec = false;
static const char *execute_hid_command(uint8_t, const uint8_t *, uint8_t, uint32_t) {
    ++exec_calls;
    if (cancel_during_exec) {
        cancel_during_exec = false;
        g_history.cancel_pending();
    }
    return fake_result;
}
''' + exec_fn + r'''
static void make_cmd(uint8_t *out, uint16_t seq, uint8_t cmd, const uint8_t *payload, uint8_t len) {
    out[0] = SYNC_0; out[1] = SYNC_1;
    out[2] = uint8_t(seq >> 8); out[3] = uint8_t(seq);
    out[4] = cmd; out[5] = len;
    if (len) memcpy(out + 6, payload, len);
}

int main() {
    const Peer udp = {1, 0x0a000001u, 50000};
    const uint8_t key_a[] = {4}, key_b[] = {5};

    // 1. Direct CommandHistory::release() contract.
    CommandHistory<4> hist;
    const Decision d1 = hist.begin(udp, 100, CMD_KEY_PRESS, key_a, 1);
    CHECK(d1.execute);
    // While pending, exact duplicate gets ERR_PENDING and different payload gets ERR_SEQ_COLLISION.
    CHECK(strcmp(hist.begin(udp, 100, CMD_KEY_PRESS, key_a, 1).status, "ERR_PENDING") == 0);
    CHECK(strcmp(hist.begin(udp, 100, CMD_KEY_PRESS, key_b, 1).status, "ERR_SEQ_COLLISION") == 0);
    // Release frees the slot; double release returns false.
    CHECK(hist.release(d1.token));
    CHECK(!hist.release(d1.token));
    CHECK(!hist.finish(d1.token, "OK"));
    // Retry of the exact same seq now executes!
    const Decision d2 = hist.begin(udp, 100, CMD_KEY_PRESS, key_a, 1);
    CHECK(d2.execute && hist.finish(d2.token, "OK"));
    CHECK(strcmp(hist.begin(udp, 100, CMD_KEY_PRESS, key_a, 1).status, "OK") == 0);
    // Out-of-bounds token rejected.
    CHECK(!hist.release(Token{99, 1}));

    // 2. Real execute_with_history(): transient ERR_BUSY does not poison seq slot.
    uint8_t frame[32] = {};
    make_cmd(frame, 42, CMD_KEY_PRESS, key_a, 1);
    char status[32] = {};
    fake_result = "ERR_BUSY";
    execute_with_history(udp, frame, 1, status);
    CHECK(strcmp(status, "ERR_BUSY") == 0 && exec_calls == 1);

    // Retry SAME seq once idle -> executes and succeeds!
    fake_result = "OK";
    execute_with_history(udp, frame, 1, status);
    CHECK(strcmp(status, "OK") == 0 && exec_calls == 2);

    // Third send of SAME seq -> returns cached OK without re-executing!
    execute_with_history(udp, frame, 1, status);
    CHECK(strcmp(status, "OK") == 0 && exec_calls == 2);

    // Different payload on SAME seq -> ERR_SEQ_COLLISION!
    uint8_t collide[32] = {};
    make_cmd(collide, 42, CMD_KEY_PRESS, key_b, 1);
    execute_with_history(udp, collide, 1, status);
    CHECK(strcmp(status, "ERR_SEQ_COLLISION") == 0 && exec_calls == 2);

    // 3. Concurrent cancel_pending() during ERR_BUSY wins -> ERR_CANCELLED cached!
    uint8_t frame2[32] = {};
    make_cmd(frame2, 43, CMD_KEY_PRESS, key_a, 1);
    fake_result = "ERR_BUSY";
    cancel_during_exec = true;
    execute_with_history(udp, frame2, 1, status);
    CHECK(strcmp(status, "ERR_CANCELLED") == 0 && exec_calls == 3);
    // Subsequent retry sees cached ERR_CANCELLED, does not re-execute.
    fake_result = "OK";
    execute_with_history(udp, frame2, 1, status);
    CHECK(strcmp(status, "ERR_CANCELLED") == 0 && exec_calls == 3);

    // 4. Uncertain HID report error stays cached (never replayed).
    uint8_t frame3[32] = {};
    make_cmd(frame3, 44, CMD_KEY_PRESS, key_a, 1);
    fake_result = "ERR_HID_REPORT";
    execute_with_history(udp, frame3, 1, status);
    CHECK(strcmp(status, "ERR_HID_REPORT") == 0 && exec_calls == 4);
    fake_result = "OK";
    execute_with_history(udp, frame3, 1, status);
    CHECK(strcmp(status, "ERR_HID_REPORT") == 0 && exec_calls == 4);
    return 0;
}
'''
    _build_and_run(tmp_path, "h26_history", harness, includes=[HID_INC])


def test_h27_hid_udp_yield_ota_cancel_tap_invalidate_and_task_check(tmp_path: Path) -> None:
    """H27/MED-12: wifi_udp_task yields on drain/noise burst, ota cancels pending, tap checks USB event, setup checks task."""
    main_src = (HID_SRC / "main.cpp").read_text(encoding="utf-8")
    udp_fn = _extract_braced(main_src, "static void wifi_udp_task(")
    ota_fn = _extract_braced(main_src, "static void ota_enter_update_mode(")
    kb_fn = _extract_braced(main_src, "static const char *execute_keyboard_command(")

    harness = r'''
#include "command_history.h"
#include "hid_safety.h"
#include "keyboard_contract.h"
#include "stop_preemption.h"
#include <atomic>
#include <cerrno>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <vector>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

using TaskHandle_t = void *;
using SemaphoreHandle_t = int;
using socklen_t = unsigned int;
constexpr int portMAX_DELAY = 0;
constexpr int WL_CONNECTED = 3;
struct sockaddr { unsigned short sa_family; };
struct in_addr { uint32_t s_addr; };
struct sockaddr_in { unsigned short sin_family; uint16_t sin_port; in_addr sin_addr; };

static std::atomic<bool> g_kill_switch_active(false), g_update_mode(false);
static std::atomic<bool> g_usb_invalidated(false), g_wifi_invalidated(false);
static std::atomic<uint32_t> g_input_reset(1);
static std::atomic<TaskHandle_t> g_udp_task(nullptr);
static localkvm_protocol::CommandHistory<8> g_history;
static int g_dedup_mux = 0;
static SemaphoreHandle_t g_input_mutex = 1;
static StuckKeyWatchdog g_watchdog(500);
static pockethid_keyboard::State g_keyboard_state;
static pockethid_stop::DatagramQueue<sockaddr_in, 8> g_udp_held;
static int g_udp_socket = -1;
struct FakeWifi { int status() const { return WL_CONNECTED; } } WiFi;
struct StopLoop {};

static unsigned g_delays = 0, g_delay_limit = 0, g_recv_calls = 0;
static bool g_sync_ready = true;
static int g_recv_mode = 0; // 0: short, 1: bad_sync, 2: bad_len, 3: bad_crc
static unsigned g_kb_sends = 0;
static bool g_invalidate_during_tap = false;

static void portENTER_CRITICAL(int *) {}
static void portEXIT_CRITICAL(int *) {}
static void xSemaphoreTake(int, int) {}
static void xSemaphoreGive(int) {}
static TaskHandle_t xTaskGetCurrentTaskHandle() { return reinterpret_cast<void *>(1); }
static int pdMS_TO_TICKS(int ms) { return ms; }
static void vTaskDelay(int) {
    ++g_delays;
    if (g_delay_limit && g_delays >= g_delay_limit) throw StopLoop{};
}
static int open_udp_socket() { return 5; }
static void close(int) {}
static bool synchronize_udp_reset(uint32_t *snap = nullptr) {
    if (g_sync_ready && snap) *snap = g_input_reset.load();
    return g_sync_ready;
}
static int recvfrom(int, void *buf, size_t, int, sockaddr *addr, socklen_t *len) {
    ++g_recv_calls;
    if (g_recv_calls > 100) throw std::runtime_error("tight spin detected without vTaskDelay");
    memset(addr, 0, sizeof(sockaddr_in));
    *len = sizeof(sockaddr_in);
    uint8_t *b = static_cast<uint8_t *>(buf);
    if (g_recv_mode == 0) { b[0] = 1; return 3; } // short
    if (g_recv_mode == 1) { memset(b, 0x11, 12); return 12; } // bad sync
    if (g_recv_mode == 2) { b[0] = SYNC_0; b[1] = SYNC_1; b[2] = 0; b[3] = 1; b[4] = CMD_PING; b[5] = 5; return 10; } // bad len
    b[0] = SYNC_0; b[1] = SYNC_1; b[2] = 0; b[3] = 1; b[4] = CMD_PING; b[5] = 0; b[6] = b[7] = b[8] = b[9] = 0;
    return 10; // bad CRC
}
static void send_udp_ack_frame(int, const sockaddr_in *, socklen_t, uint16_t, uint8_t, const char *) {}
static void engage_kill_switch() { g_kill_switch_active = true; }
static void execute_with_history(const localkvm_protocol::Peer &, const uint8_t *, uint32_t, char (&s)[32]) {
    strcpy(s, "OK");
}
static uint32_t millis() { return 100; }
static bool release_all_inputs_locked() { g_keyboard_state.release_all(); return true; }
static void consume_usb_event_locked() {
    const bool u = g_usb_invalidated.exchange(false), w = g_wifi_invalidated.exchange(false);
    if (u || w) { g_keyboard_state.release_all(); ++g_input_reset; }
}
static const char *hid_preflight_locked(uint32_t) { consume_usb_event_locked(); return nullptr; }
static void sync_keyboard_watchdog_locked(unsigned before) {
    pockethid_keyboard::sync_watchdog(g_watchdog, before, g_keyboard_state.input_count(), millis());
}
static const char *send_keyboard_report_locked() { ++g_kb_sends; return nullptr; }
static const char *keyboard_result(pockethid_keyboard::Result r) {
    return r == pockethid_keyboard::Result::OK ? "OK" : "ERR";
}
static void preemptible_tap_delay(uint32_t, const pockethid_keyboard::TapToken &) {
    if (g_invalidate_during_tap) g_usb_invalidated = true;
}
''' + kb_fn + "\n" + udp_fn + "\n" + ota_fn + r'''
int main() {
    // 1. synchronize_udp_reset() staying false must yield via vTaskDelay(1) immediately.
    g_sync_ready = false; g_delays = 0; g_delay_limit = 3; g_recv_calls = 0;
    try { wifi_udp_task(nullptr); } catch (const StopLoop &) {}
    CHECK(g_delays == 3 && g_recv_calls == 0);

    // 2. Consecutive short, non-sync, bad-len, bad-CRC datagrams must yield every kMaxDrainPerPoll (16).
    g_sync_ready = true;
    for (int mode = 0; mode < 4; ++mode) {
        g_recv_mode = mode; g_delays = 0; g_delay_limit = 2; g_recv_calls = 0;
        try { wifi_udp_task(nullptr); } catch (const StopLoop &) {}
        CHECK(g_delays == 2 && g_recv_calls == 2 * pockethid_stop::kMaxDrainPerPoll);
    }

    // 3. ota_enter_update_mode() must cancel pending history entries.
    const localkvm_protocol::Peer peer = {1, 0x01020304u, 6000};
    const uint8_t key[] = {4};
    const auto d = g_history.begin(peer, 77, CMD_TYPE_TEXT, key, 1);
    CHECK(d.execute);
    ota_enter_update_mode();
    CHECK(g_update_mode && g_kill_switch_active);
    CHECK(!g_history.finish(d.token, "OK"));
    CHECK(strcmp(g_history.begin(peer, 77, CMD_TYPE_TEXT, key, 1).status, "ERR_CANCELLED") == 0);

    // 4. execute_keyboard_command() must consume USB invalidation before finish_tap().
    g_update_mode = false; g_kill_switch_active = false;
    g_kb_sends = 0; g_invalidate_during_tap = true;
    const uint8_t tap_payload[] = {4};
    const char *res = execute_keyboard_command(CMD_KEY_TAP, tap_payload, 1, g_input_reset.load());
    CHECK(strcmp(res, "ERR_CANCELLED") == 0);
    CHECK(g_kb_sends == 1); // Only initial press sent; cleanup did not send active report after USB loss.
    return 0;
}
'''
    _build_and_run(tmp_path, "h27_hid_fixes", harness, includes=[HID_INC])
    # Verify setup() checks xTaskCreatePinnedToCore return value.
    setup_fn = _extract_braced(main_src, "void setup(")
    assert "xTaskCreatePinnedToCore(" in setup_fn
    assert "!= pdPASS" in setup_fn and "engage_kill_switch();" in setup_fn


def test_h28_tailnet_hd_survives_display_sleep_and_rearms_on_usb_replug(tmp_path: Path) -> None:
    """H28: tailnet_hd stays in HD loop across >12s HDMI blanking, reports honest health, self-recovers, rearms on gone."""
    for name in ("d7_trial.cpp", "d7_trial.h", "capture_health.h"):
        shutil.copyfile(CAPTURE_SRC / name, tmp_path / name)
    (tmp_path / "video.h").write_text("#pragma once\nvoid video_reconfigure(bool);\nvoid video_health_tick();\n")
    (tmp_path / "fake_sdk.h").write_text(r'''
#pragma once
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
using esp_err_t = int;
constexpr int ESP_OK = 0;
using uvc_host_stream_hdl_t = void *;
struct httpd_req_t {};
struct uvc_host_stream_format_t { int format = 0; unsigned h_res = 0, v_res = 0; float fps = 0; };
constexpr int UVC_VS_FORMAT_MJPEG = 1, USB_TRANSFER_STATUS_COMPLETED = 0;
constexpr int MALLOC_CAP_SPIRAM = 1, MALLOC_CAP_8BIT = 2;
struct usb_transfer_t;
using usb_transfer_cb_t = void(*)(usb_transfer_t *);
struct usb_transfer_t {
    int num_isoc_packets = 0; unsigned bEndpointAddress = 0;
    usb_transfer_cb_t callback = nullptr; uint8_t *data_buffer = nullptr; size_t data_buffer_size = 0;
    struct { int actual_num_bytes = 0, num_bytes = 0, status = 0; } isoc_packet_desc[1];
};
static int64_t fake_now = 0;
static void (*fake_delay_hook)() = nullptr;
static uint8_t fake_ram[65536] = {}, fake_digest[32] = {}, fake_report[8] = {};
inline int64_t esp_timer_get_time() { return fake_now; }
inline int pdMS_TO_TICKS(int ms) { return ms; }
inline void vTaskDelay(int ms) { fake_now += int64_t(ms) * 1000; if (fake_delay_hook) fake_delay_hook(); }
inline void *heap_caps_malloc(size_t n, int) { return malloc(n); }
inline int mbedtls_sha256(const uint8_t *, size_t, uint8_t *out, int) { memcpy(out, fake_digest, 32); return 0; }
inline int uvc_host_stream_format_select(uvc_host_stream_hdl_t, uvc_host_stream_format_t *) { return 0; }
inline int uvc_host_stream_stop(uvc_host_stream_hdl_t) { return 0; }
inline int uvc_host_stream_start(uvc_host_stream_hdl_t) { return 0; }
inline int uvc_host_stream_send_custom_request(uvc_host_stream_hdl_t, int type, int, int, int, int, uint8_t *report) {
    if (type == 0x21) {
        memcpy(fake_report, report, 8);
        if (report[0] == 0xb6) fake_ram[(unsigned(report[1]) << 8) | report[2]] = report[3];
    } else {
        memcpy(report, fake_report, 8);
        if (report[0] == 0xb5) report[3] = fake_ram[(unsigned(report[1]) << 8) | report[2]];
    }
    return 0;
}
''')
    for hdr in (
        "esp_http_server.h", "esp_timer.h", "esp_heap_caps.h",
        "freertos/FreeRTOS.h", "freertos/task.h", "mbedtls/sha256.h",
        "usb/usb_host.h", "usb/uvc_host.h",
    ):
        p = tmp_path / hdr
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('#include "fake_sdk.h"\n')

    driver = r'''
#include "d7_trial.cpp"
#include "capture_health.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

static capture::Supervisor supervisor;
static int64_t opened_at = 0, published_at = 0;
static bool reconfiguring = false;
static std::atomic<unsigned> g_frames(3);
static std::atomic<bool> g_gone(false);
static bool saw_stalled = false, saw_power_cycle = false, saw_hd_stalled_phase = false, saw_recovered = false;

void video_reconfigure(bool active) {
    if (active) published_at = 0;
    else opened_at = fake_now;
    reconfiguring = active;
}
void video_health_tick() {
    capture::Sample s;
    s.now_us = fake_now; s.opened_at = opened_at; s.published_at = published_at;
    s.open = !g_gone; s.reconfiguring = reconfiguring; s.gone_seen = g_gone;
    const capture::Health h = supervisor.tick(s);
    if (!strcmp(h.state, "stalled")) saw_stalled = true;
    if (!strcmp(h.state, "power_cycle_required")) saw_power_cycle = true;
    if (!strcmp(phase.load(), "hd_stalled")) saw_hd_stalled_phase = true;
    if (saw_power_cycle && h.fresh && !strcmp(phase.load(), "hd_frames")) saw_recovered = true;
}
extern "C" esp_err_t __real_usb_host_transfer_submit(usb_transfer_t *) { return 0; }

int main() {
    memcpy(fake_digest, stock_hash, 32);
    memcpy(fake_ram + entry, original_entry, 3);
    const uint8_t rev[] = {0xd7, 0x10, 0x9a}; memcpy(fake_ram + 0xf800, rev, 3);
    memcpy(fake_ram + 0xc60c + 5 * 21, timing, 21);
    memcpy(fake_ram + 0xc60c, timing1080, 21);
    for (const auto &f : fields) memcpy(fake_ram + f.addr, f.stock, f.n);

    // Scenario 1: HD starts, then 35s HDMI blanking (target display sleep), then wakes up!
    static unsigned ticks = 0;
    fake_delay_hook = []() {
        if (!d7_hd_active()) return;
        ++ticks;
        if (ticks == 1 || ticks == 2) {
            ++g_frames; published_at = fake_now;
        } else if (ticks == 350) {
            // 35s later: still active in HD loop (NOT downgraded to VGA!) and health reported power_cycle_required.
            CHECK(d7_hd_active() && saw_stalled && saw_power_cycle && saw_hd_stalled_phase);
            ++g_frames; published_at = fake_now; // Target monitor wakes up!
        } else if (ticks == 353) {
            CHECK(saw_recovered && supervisor.self_recoveries == 1);
            CHECK(d7_request_mode(1280, 10, 2)); // Local operator cleanly switches mode.
        }
    };
    CHECK(d7_mode_pending());
    d7_test_stream(reinterpret_cast<void *>(1), g_frames, g_gone);
    CHECK(ticks == 353 && saw_recovered && !d7_hd_active() && !d7_hook_installed());
    CHECK(d7_mode_pending()); // New 1280 mode is pending.

    // Scenario 2: USB disconnect (gone=true) exits and re-arms d7_mode_pending() for USB replug.
    ticks = 0;
    fake_delay_hook = []() {
        if (!d7_hd_active()) return;
        if (++ticks == 2) g_gone = true;
    };
    d7_test_stream(reinterpret_cast<void *>(1), g_frames, g_gone);
    CHECK(g_gone && !d7_hd_active() && d7_mode_pending()); // Re-armed!
    return 0;
}
'''
    _build_and_run(
        tmp_path,
        "h28_tailnet_hd",
        driver,
        includes=[tmp_path],
        flags=["-DWK_TAILNET=1", "-DWK_D7_HD_TRIAL", "-DWK_D7_PACKET_TRACE=0"],
    )


def test_h29_timer_sleep_survives_spurious_notifications(tmp_path: Path) -> None:
    """H29: timer_sleep() stops running timer before/after and loops until deadline without aborting."""
    main_src = (CAPTURE_SRC / "main.cpp").read_text(encoding="utf-8")
    extracted = (
        _extract_braced(main_src, "static void stop_timer(")
        + "\n"
        + _extract_braced(main_src, "static void timer_sleep(")
    )
    harness = r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

using esp_err_t = int;
using esp_timer_handle_t = int;
using TaskHandle_t = void *;
constexpr int ESP_OK = 0, ESP_ERR_INVALID_STATE = 0x103, pdTRUE = 1, portMAX_DELAY = -1;
#define ESP_ERROR_CHECK(x) do { if ((x) != ESP_OK) { std::fprintf(stderr, "ESP_ERROR_CHECK failed: %d\n", int(x)); std::exit(2); } } while(0)

static int64_t fake_now = 10000;
static bool timer_running = false;
static int64_t timer_fire_at = 0;
static unsigned start_calls = 0, stop_calls = 0, spurious_left = 0;
static bool pending_notify = false;

static int64_t esp_timer_get_time() { return fake_now; }
static TaskHandle_t xTaskGetCurrentTaskHandle() { return reinterpret_cast<void *>(42); }
static esp_err_t esp_timer_stop(esp_timer_handle_t) {
    ++stop_calls;
    if (!timer_running) return ESP_ERR_INVALID_STATE;
    timer_running = false;
    return ESP_OK;
}
static esp_err_t esp_timer_start_once(esp_timer_handle_t, uint64_t us) {
    ++start_calls;
    if (timer_running) return ESP_ERR_INVALID_STATE; // Exact ESP-IDF abort bug if unstopped!
    timer_running = true;
    timer_fire_at = fake_now + int64_t(us);
    return ESP_OK;
}
static uint32_t ulTaskNotifyTake(int, int timeout) {
    if (timeout == 0) {
        const uint32_t had = pending_notify ? 1 : 0;
        pending_notify = false;
        return had;
    }
    if (spurious_left > 0) {
        --spurious_left;
        // Spurious wakeup 2500 us early while timer is STILL running!
        fake_now += 2500;
        if (fake_now >= timer_fire_at) timer_running = false;
        return 1;
    }
    if (timer_running) {
        fake_now = timer_fire_at;
        timer_running = false;
    }
    return 1;
}
''' + extracted + r'''
int main() {
    TaskHandle_t waiter = nullptr;
    // 1. Zero sleep returns immediately without arming timer.
    timer_sleep(1, waiter, 0);
    CHECK(start_calls == 0 && !timer_running);

    // 2. Three spurious notifications during a 10000 us sleep must never trigger ESP_ERR_INVALID_STATE.
    spurious_left = 3;
    const int64_t t0 = fake_now;
    timer_sleep(1, waiter, 10000);
    CHECK(fake_now == t0 + 10000);
    CHECK(!timer_running);
    CHECK(start_calls == 4); // 1 initial + 3 re-arms after spurious wakeups
    CHECK(stop_calls >= 4);

    // 3. Back-to-back sleep with a pre-existing stale pending notification works cleanly.
    pending_notify = true;
    spurious_left = 0;
    const int64_t t1 = fake_now;
    timer_sleep(1, waiter, 3000);
    CHECK(fake_now == t1 + 3000 && !timer_running && !pending_notify);
    return 0;
}
'''
    _build_and_run(tmp_path, "h29_timer_sleep", harness)


def test_medium_tailnet_auth_key_wipe_no_monitor_race(tmp_path: Path) -> None:
    """Medium: auth_key[] wiped only on ml_coord_task in __wrap_ml_policy_apply(), never from monitor."""
    source = (CAPTURE_SRC / "tailnet.cpp").read_text(encoding="utf-8")
    wipe_fn = _extract_braced(source, "void wipe_auth_key(")
    finish_fn = _extract_braced(source, "void finish_enrollment(")
    wrap_fn = _extract_braced(source, 'extern "C" bool __wrap_ml_policy_apply(')
    assert "auth_key" not in finish_fn.replace('"auth_key"', "").replace("// Do not zero auth_key[]", "").split("enrolled=true;")[0] or "key[i]=0" not in finish_fn
    assert "wipe_auth_key();" in _extract_braced(source, "void tailnet_start(")

    harness = r'''
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

using esp_err_t = int;
using nvs_handle_t = int;
struct cJSON {};
constexpr int ESP_OK = 0, ESP_ERR_NVS_NOT_FOUND = 0x1102, NVS_READWRITE = 1;
constexpr const char *NVS_SPACE = "pk_tailnet";
static char auth_key[128] = "tskey-auth-synthetic-test-only";
static std::atomic<bool> enrolled(false), auth_key_wiped(false);
static bool real_apply_result = false;
static unsigned nvs_erased = 0, nvs_committed = 0;

static esp_err_t nvs_open(const char *, int, nvs_handle_t *h) { *h = 1; return ESP_OK; }
static esp_err_t nvs_erase_key(nvs_handle_t, const char *) { ++nvs_erased; return ESP_OK; }
static esp_err_t nvs_set_u8(nvs_handle_t, const char *, uint8_t) { return ESP_OK; }
static esp_err_t nvs_commit(nvs_handle_t) { ++nvs_committed; return ESP_OK; }
static void nvs_close(nvs_handle_t) {}
static void seed_clock(const cJSON *) {}
static bool probe(bool) { return true; }
struct FakeGate { template<class F> void map_applied(bool, F) {} } gate;
extern "C" bool __real_ml_policy_apply(const cJSON *) { return real_apply_result; }
''' + wipe_fn + "\n" + finish_fn + "\n" + wrap_fn + r'''
int main() {
    // 1. finish_enrollment() erases NVS and marks enrolled, but NEVER mutates auth_key[] (monitor task).
    finish_enrollment();
    CHECK(enrolled.load() && nvs_erased == 1 && nvs_committed == 1);
    CHECK(strcmp(auth_key, "tskey-auth-synthetic-test-only") == 0);

    // 2. Rejected map does NOT wipe auth_key[] yet.
    real_apply_result = false;
    CHECK(!__wrap_ml_policy_apply(nullptr));
    CHECK(!auth_key_wiped.load() && auth_key[0] == 't');

    // 3. Accepted map on ml_coord_task wipes auth_key[] synchronously via volatile writes.
    real_apply_result = true;
    CHECK(__wrap_ml_policy_apply(nullptr));
    CHECK(auth_key_wiped.load());
    volatile const unsigned char *p = reinterpret_cast<volatile const unsigned char *>(auth_key);
    for (size_t i = 0; i < sizeof(auth_key); ++i) CHECK(p[i] == 0);
    return 0;
}
'''
    _build_and_run(tmp_path, "tailnet_wipe", harness, flags=["-O2"])


def test_medium_capture_main_lost_ip_features_reboot_and_command_route(tmp_path: Path) -> None:
    """Medium: IP_EVENT_STA_LOST_IP, /connect capture_health feature, reboot_task check, /command route binding."""
    main_src = (CAPTURE_SRC / "main.cpp").read_text(encoding="utf-8")
    assert r'\"features\":{\"sequence\":1,\"frame_meta\":1,\"uart_retry\":1,\"capture_health\":1}' in _extract_braced(
        main_src, "static esp_err_t connect_handler("
    )
    app_main = _extract_braced(main_src, 'extern "C" void app_main(')
    assert "IP_EVENT_STA_LOST_IP" in app_main
    ota_fn = _extract_braced(main_src, "static esp_err_t ota_handler(")
    assert 'xTaskCreate(reboot_task,"ota-reboot",2048,nullptr,3,nullptr)!=pdPASS' in ota_fn
    assert "esp_restart();" in ota_fn

    net_ev = _extract_braced(main_src, "static void network_event(")
    cmd_fn = _extract_braced(main_src, "static esp_err_t command_handler(")
    harness = r'''
#include "tailnet_guard.h"
#include "wireless_wire.h"
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

using esp_event_base_t = const char *;
using esp_err_t = int;
constexpr const char *IP_EVENT = "IP";
constexpr const char *WIFI_EVENT = "WIFI";
constexpr int32_t IP_EVENT_STA_GOT_IP = 1, IP_EVENT_STA_LOST_IP = 2, WIFI_EVENT_STA_DISCONNECTED = 3;
constexpr int portMAX_DELAY = 0;

static std::atomic<bool> online(false), sequence_cancel(false);
static std::atomic<uint32_t> link_epoch(10);
static std::atomic<unsigned> commands(0);
static int control_mutex = 1;
static uint32_t uart_session = 7, network_seq = 0, session_binding = 0;
static char session[33] = "0123456789abcdef0123456789abcdef";
static bool last_ok = false, active_flag = true;
static wireless::Packet last_command = {};
static wireless::AbsoluteCapability absolute_capability;
static struct { bool running() const { return false; } void forget() {} } player;
static unsigned uart_calls = 0;

static void xSemaphoreTake(int, int) {}
static void xSemaphoreGive(int) {}
static bool control_active() { return active_flag; }
static int hex_digit(char c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1; }
static bool uart_command(uint8_t, const uint8_t *) { ++uart_calls; return true; }

struct httpd_req_t {
    int content_len = 0;
    uint32_t binding = 0;
    std::string body;
    std::string status = "200 OK";
    std::string reply;
};
static bool authenticate(httpd_req_t *req, uint32_t *binding = nullptr) { if (binding) *binding = req->binding; return true; }
static bool read_body(httpd_req_t *req, char *out, size_t cap) {
    if (req->body.size() >= cap) return false;
    memcpy(out, req->body.c_str(), req->body.size() + 1);
    return true;
}
static esp_err_t error(httpd_req_t *req, const char *s, const char *m) { req->status = s; req->reply = m; return 0; }
static esp_err_t json_reply(httpd_req_t *req, const char *t) { req->status = "200 OK"; req->reply = t; return 0; }

// Minimal stub cJSON tailored for command_handler tests.
struct cJSON {
    enum Kind { OBJ, STR, NUM } kind;
    std::string str;
    double valuedouble = 0;
    const char *valuestring = nullptr;
    cJSON *s = nullptr, *q = nullptr, *r = nullptr;
};
static cJSON g_root, g_s, g_q, g_r;
static cJSON *cJSON_ParseWithOpts(const char *, const char **, bool) { return &g_root; }
static void cJSON_Delete(cJSON *) {}
static bool cJSON_IsObject(const cJSON *c) { return c && c->kind == cJSON::OBJ; }
static bool cJSON_IsString(const cJSON *c) { return c && c->kind == cJSON::STR; }
static bool cJSON_IsNumber(const cJSON *c) { return c && c->kind == cJSON::NUM; }
static int cJSON_GetArraySize(const cJSON *) { return 3; }
static cJSON *cJSON_GetObjectItemCaseSensitive(const cJSON *obj, const char *key) {
    if (!strcmp(key, "session")) return obj->s;
    if (!strcmp(key, "seq")) return obj->q;
    if (!strcmp(key, "report")) return obj->r;
    return nullptr;
}
''' + net_ev + "\n" + cmd_fn + r'''
static httpd_req_t send_cmd(uint32_t seq, uint32_t req_binding) {
    g_s.kind = cJSON::STR; g_s.str = session; g_s.valuestring = g_s.str.c_str();
    g_q.kind = cJSON::NUM; g_q.valuedouble = double(seq);
    g_r.kind = cJSON::STR; g_r.str = "000004000000000000000000"; g_r.valuestring = g_r.str.c_str();
    g_root.kind = cJSON::OBJ; g_root.s = &g_s; g_root.q = &g_q; g_root.r = &g_r;
    httpd_req_t req;
    req.binding = req_binding;
    req.body = "{}";
    req.content_len = 2;
    command_handler(&req);
    return req;
}

int main() {
    // 1. IP_EVENT_STA_LOST_IP clears online, sets sequence_cancel, advances link_epoch.
    network_event(nullptr, IP_EVENT, IP_EVENT_STA_GOT_IP, nullptr);
    CHECK(online.load() && link_epoch.load() == 10);
    sequence_cancel = false;
    network_event(nullptr, IP_EVENT, IP_EVENT_STA_LOST_IP, nullptr);
    CHECK(!online.load() && sequence_cancel.load() && link_epoch.load() == 11);

    // 2. /command route binding under WK_TAILNET=1.
    // LAN session (binding 0) accepts LAN, rejects TAILNET.
    session_binding = 0; network_seq = 0; uart_calls = 0;
    CHECK(send_cmd(1, tailnet::BOUND | 1u).status == "409 Conflict" && uart_calls == 0);
    CHECK(send_cmd(1, 0).status == "200 OK" && uart_calls == 1);
    // TAILNET cannot even read LAN's retained duplicate.
    CHECK(send_cmd(1, tailnet::BOUND | 1u).status == "409 Conflict" && uart_calls == 1);

    // TAILNET session (BOUND|5) accepts BOUND|5, rejects LAN (0) and rejects stale epoch (BOUND|4) for new seq!
    session_binding = tailnet::BOUND | 5u; network_seq = 0; uart_calls = 0;
    CHECK(send_cmd(1, 0).status == "409 Conflict" && uart_calls == 0);
    CHECK(send_cmd(1, tailnet::BOUND | 4u).status == "409 Conflict" && uart_calls == 0);
    CHECK(send_cmd(1, tailnet::BOUND | 5u).status == "200 OK" && uart_calls == 1);
    // LAN cannot read TAILNET's retained duplicate; same route can.
    CHECK(send_cmd(1, 0).status == "409 Conflict" && uart_calls == 1);
    CHECK(send_cmd(1, tailnet::BOUND | 5u).status == "200 OK" && uart_calls == 1);
    return 0;
}
'''
    _build_and_run(tmp_path, "capture_main_mediums", harness, includes=[CAPTURE_SRC, WIRE_INC], flags=["-DWK_TAILNET=1"])


def test_medium_video_after_validation_and_metadata_truncation_guard(tmp_path: Path) -> None:
    """Medium: video.cpp rejects negative/non-digit/overflow `after` and guards snprintf in video_metadata()."""
    for name in ("video.cpp", "video.h", "d7_trial.h", "capture_health.h"):
        shutil.copyfile(CAPTURE_SRC / name, tmp_path / name)
    (tmp_path / "settings.h").write_text("#define WK_WIDTH 320\n#define WK_HEIGHT 180\n#define WK_FPS 10\n")
    (tmp_path / "fake.h").write_text(r'''
#pragma once
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
using esp_err_t = int;
constexpr int ESP_OK = 0, ESP_FAIL = -1, ESP_ERR_NOT_FOUND = 1, ESP_ERR_HTTPD_RESULT_TRUNC = 2, ESP_INTR_FLAG_LEVEL1 = 1;
constexpr int MALLOC_CAP_SPIRAM = 1, MALLOC_CAP_8BIT = 2, pdTRUE = 1, pdPASS = 1, portMAX_DELAY = -1;
#define configASSERT(x) assert(x)
#define ESP_ERROR_CHECK(x) assert((x) == 0)
#define pdMS_TO_TICKS(x) (x)
static int64_t fake_now = 1000000;
using SemaphoreHandle_t = int;
inline int xSemaphoreCreateMutex() { return 1; }
inline int xSemaphoreTake(int, int) { return 1; }
inline void xSemaphoreGive(int) {}
inline void vTaskDelay(int ms) { fake_now += int64_t(ms) * 1000; }
inline int xTaskCreate(void(*)(void*), const char*, int, void*, int, void*) { return 1; }
inline int64_t esp_timer_get_time() { return fake_now; }
inline void *heap_caps_malloc(size_t n, int) { return malloc(n); }
inline uint32_t esp_rom_crc32_le(uint32_t, const uint8_t *, uint32_t) { return 0xdeadbeefu; }
struct httpd_req_t {
    std::string query;
    std::map<std::string, std::string> kv;
    std::string status = "200 OK", body;
    std::map<std::string, std::string> headers;
};
inline size_t httpd_req_get_url_query_len(httpd_req_t *r) { return r->query.size(); }
inline int httpd_req_get_url_query_str(httpd_req_t *r, char *buf, size_t cap) {
    if (r->query.empty()) return ESP_ERR_NOT_FOUND;
    if (r->query.size() >= cap) return ESP_ERR_HTTPD_RESULT_TRUNC;
    memcpy(buf, r->query.c_str(), r->query.size() + 1);
    return ESP_OK;
}
static httpd_req_t *g_active_req = nullptr;
inline int httpd_query_key_value(const char *, const char *key, char *val, size_t cap) {
    if (!g_active_req) return ESP_ERR_NOT_FOUND;
    auto it = g_active_req->kv.find(key);
    if (it == g_active_req->kv.end()) return ESP_ERR_NOT_FOUND;
    if (it->second.size() >= cap) return ESP_ERR_HTTPD_RESULT_TRUNC;
    memcpy(val, it->second.c_str(), it->second.size() + 1);
    return ESP_OK;
}
inline int httpd_resp_set_status(httpd_req_t *r, const char *s) { r->status = s; return 0; }
inline int httpd_resp_set_hdr(httpd_req_t *r, const char *k, const char *v) { r->headers[k] = v; return 0; }
inline int httpd_resp_set_type(httpd_req_t *, const char *) { return 0; }
inline int httpd_resp_sendstr(httpd_req_t *r, const char *s) { r->body = s; return 0; }
inline int httpd_resp_send(httpd_req_t *r, const char *s, size_t n) { r->body.assign(s, n); return 0; }
constexpr int UVC_VS_FORMAT_MJPEG = 1, UVC_HOST_DEVICE_DISCONNECTED = 2;
constexpr int UVC_HOST_FRAME_BUFFER_OVERFLOW = 3, UVC_HOST_FRAME_BUFFER_UNDERFLOW = 4;
constexpr int UVC_HOST_DRIVER_EVENT_DEVICE_CONNECTED = 5, USB_HOST_LIB_EVENT_FLAGS_NO_CLIENTS = 1;
using uvc_host_stream_hdl_t = void *;
struct uvc_host_stream_format_t { int format = 0; unsigned h_res = 0, v_res = 0; float fps = 0; };
struct uvc_host_frame_t { uvc_host_stream_format_t vs_format; uint8_t *data = nullptr; size_t data_len = 0; };
struct uvc_host_frame_info_t { int format = 0; unsigned h_res = 0, v_res = 0; uint32_t default_interval = 0; };
struct uvc_host_stream_event_data_t { int type = 0; };
struct uvc_host_driver_event_data_t { int type = 0; struct { uint8_t dev_addr = 0, uvc_stream_index = 0; } device_connected; };
struct uvc_host_stream_config_t {
    struct { int vid = 0, pid = 0; } usb;
    void(*event_cb)(const uvc_host_stream_event_data_t *, void *) = nullptr;
    bool(*frame_cb)(const uvc_host_frame_t *, void *) = nullptr;
    void *user_ctx = nullptr; uvc_host_stream_format_t vs_format;
    struct { unsigned number_of_frame_buffers = 0, frame_size = 0, frame_heap_caps = 0, number_of_urbs = 0, urb_size = 0; } advanced;
};
struct usb_host_config_t { int intr_flags = 0; };
struct uvc_host_driver_config_t {
    int driver_task_stack_size = 0, driver_task_priority = 0, xCoreID = 0; bool create_background_task = false;
    void(*event_cb)(const uvc_host_driver_event_data_t *, void *) = nullptr;
};
inline int uvc_host_get_frame_list(uint8_t, uint8_t, uvc_host_frame_info_t(*)[16], size_t *n) { *n = 0; return 0; }
inline int uvc_host_stream_open(uvc_host_stream_config_t *, int, uvc_host_stream_hdl_t *s) { *s = reinterpret_cast<void *>(1); return 0; }
inline int uvc_host_stream_start(uvc_host_stream_hdl_t) { return 0; }
inline int uvc_host_stream_close(uvc_host_stream_hdl_t) { return 0; }
inline int usb_host_lib_handle_events(int, uint32_t *) { return 0; }
inline int usb_host_device_free_all() { return 0; }
inline int usb_host_install(usb_host_config_t *) { return 0; }
inline int uvc_host_install(uvc_host_driver_config_t *) { return 0; }
''')
    for hdr in (
        "esp_http_server.h", "esp_heap_caps.h", "esp_timer.h", "esp_rom_crc.h",
        "freertos/FreeRTOS.h", "freertos/task.h", "freertos/semphr.h",
        "usb/usb_host.h", "usb/uvc_host.h",
    ):
        p = tmp_path / hdr
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('#include "fake.h"\n')

    driver = r'''
#include "video.cpp"
#include <cstdio>
#include <cstdlib>
#include <iostream>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

const char *wireless_boot_id() { return "0123456789abcdef0123456789abcdef"; }
int64_t wireless_input_at() { return 900000; }

int main() {
    mutex = xSemaphoreCreateMutex();
    latest = new uint8_t[LIMIT];
    outgoing = new uint8_t[LIMIT];
    camera_step();
    uint8_t jpeg[] = {0xff, 0xd8, 0x00, 0x01, 0xff, 0xd9};
    uvc_host_frame_t f = {};
    f.vs_format.format = UVC_VS_FORMAT_MJPEG;
    f.vs_format.h_res = 320; f.vs_format.v_res = 180;
    f.data = jpeg; f.data_len = sizeof(jpeg);
    for (int i = 0; i < 8; ++i) {
        fake_now += 10000;
        on_frame(&f, reinterpret_cast<void *>(callback_token.load()));
    }

    // 1. Direct parse_u64_decimal checks.
    uint64_t val = 0;
    CHECK(parse_u64_decimal("0", val) && val == 0);
    CHECK(parse_u64_decimal("18446744073709551615", val) && val == UINT64_MAX);
    const char *bad_u64[] = {"", "-1", "-0", "+1", " 1", "1 ", "abc", "12abc", "0x10", "18446744073709551616", "99999999999999999999999"};
    for (const char *s : bad_u64) CHECK(!parse_u64_decimal(s, val));

    // 2. video_snapshot() rejects invalid `after` with 400 Bad Request, accepts valid `after=7`.
    for (const char *s : bad_u64) {
        httpd_req_t req;
        req.query = std::string("after=") + s;
        req.kv["after"] = s;
        req.kv["boot"] = wireless_boot_id();
        g_active_req = &req;
        video_snapshot(&req);
        CHECK(req.status == "400 Bad Request");
    }
    {
        httpd_req_t ok_req;
        ok_req.query = "after=7";
        ok_req.kv["after"] = "7";
        ok_req.kv["boot"] = wireless_boot_id();
        g_active_req = &ok_req;
        video_snapshot(&ok_req);
        CHECK(ok_req.status == "200 OK" && ok_req.body.size() == sizeof(jpeg));
    }
    g_active_req = nullptr;

    // 3. format_video_metadata() never overruns its buffer and cleanly signals false on truncation.
    char full[1400];
    CHECK(format_video_metadata(full, sizeof(full), wireless_boot_id(), capture_epoch, fake_now, 900000, history));
    const size_t exact_len = strlen(full);
    CHECK(exact_len > 200 && exact_len < sizeof(full));
    const size_t probes[] = {0, 1, 2, 10, 64, 150, 220, exact_len - 1, exact_len};
    for (size_t cap : probes) {
        char guarded[1600];
        memset(guarded, 0xA5, sizeof(guarded));
        const bool ok = format_video_metadata(guarded, cap, wireless_boot_id(), capture_epoch, fake_now, 900000, history);
        CHECK(!ok);
        for (size_t j = cap; j < sizeof(guarded); ++j) CHECK(uint8_t(guarded[j]) == 0xA5);
    }
    char exact_buf[1600];
    memset(exact_buf, 0xA5, sizeof(exact_buf));
    CHECK(format_video_metadata(exact_buf, exact_len + 1, wireless_boot_id(), capture_epoch, fake_now, 900000, history));
    CHECK(strcmp(exact_buf, full) == 0);
    for (size_t j = exact_len + 1; j < sizeof(exact_buf); ++j) CHECK(uint8_t(exact_buf[j]) == 0xA5);

    std::cout << full << '\n';
    delete[] latest; delete[] outgoing;
    return 0;
}
'''
    ran = _build_and_run(tmp_path, "video_mediums", driver, includes=[tmp_path, WIRE_INC])
    meta = json.loads(ran.stdout)
    assert meta["id"] == 8 and len(meta["history"]) == 8


def test_medium_wireless_wire_slide_and_frame_start_timeout(tmp_path: Path) -> None:
    """Medium: wireless_wire.h Parser slides 1 byte forward on bad version/CRC and anchors timeout to frame start."""
    harness = r'''
#include "wireless_wire.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

int main() {
    wireless::Packet expected = {};
    expected.op = wireless::REPORT;
    expected.session = 0x11223344u;
    expected.seq = 99;
    expected.data[2] = 0x04;
    uint8_t valid[wireless::SIZE];
    wireless::encode(expected, valid);

    // 1. Every prefix length 1..27 starting with false 0xAA 0x55 0x02 before valid packet (no trailing bytes!).
    for (size_t prefix_len = 1; prefix_len <= 27; ++prefix_len) {
        std::vector<uint8_t> stream(prefix_len, 0x33);
        stream[0] = 0xaa;
        if (prefix_len >= 2) stream[1] = 0x55;
        if (prefix_len >= 3) stream[2] = 0x02;
        stream.insert(stream.end(), valid, valid + wireless::SIZE);
        wireless::Parser p; wireless::Packet out = {};
        bool got = false;
        for (size_t i = 0; i < stream.size(); ++i) {
            const bool hit = p.feed(stream[i], 100, out);
            CHECK(hit == (i + 1 == stream.size()));
            if (hit) got = true;
        }
        CHECK(got && out.op == expected.op && out.session == expected.session && out.seq == expected.seq);
    }

    // 2. Chained false headers [0xAA 0x55 0x02 ..] [0xAA 0x55 0x03 ..] [0xAA 0x55 0xAA 0x55 0x02 valid].
    {
        std::vector<uint8_t> stream = {0xaa, 0x55, 0x02, 0x01, 0xaa, 0x55, 0x03, 0xaa, 0x55};
        stream.insert(stream.end(), valid, valid + wireless::SIZE);
        wireless::Parser p; wireless::Packet out = {};
        bool got = false;
        for (uint8_t b : stream) if (p.feed(b, 500, out)) got = true;
        CHECK(got && out.seq == expected.seq);
    }

    // 3. Valid packet starting at byte 26 (0xAA 0x55) or byte 27 (0xAA) of a bad-CRC frame.
    for (size_t off : {size_t(26), size_t(27)}) {
        std::vector<uint8_t> stream(off, 0x77);
        stream[0] = 0xaa; stream[1] = 0x55; stream[2] = 0x02;
        stream.insert(stream.end(), valid, valid + wireless::SIZE);
        wireless::Parser p; wireless::Packet out = {};
        bool got = false;
        for (uint8_t b : stream) if (p.feed(b, 700, out)) got = true;
        CHECK(got && out.seq == expected.seq);
    }

    // 4. Frame-start timeout anchoring: slow inter-byte trickle (>50 ms total, each gap <= 25 ms) must expire!
    {
        wireless::Parser p; wireless::Packet out = {};
        uint32_t t = 1000;
        for (unsigned i = 0; i < wireless::SIZE; ++i) {
            CHECK(!p.feed(valid[i], t, out));
            t += 20; // Total span 540 ms >> 50 ms even though every gap is 20 ms!
        }
    }

    // 5. uint32_t wraparound across 0xFFFFFFFF -> 0x00000000.
    {
        wireless::Parser p; wireless::Packet out = {};
        CHECK(!p.feed(valid[0], 0xFFFFFFF0u, out));
        CHECK(!p.feed(valid[1], 0xFFFFFFFCu, out));
        // Still within 50 ms at 0x00000022 (elapsed == 50 ms).
        for (unsigned i = 2; i < wireless::SIZE - 1; ++i) CHECK(!p.feed(valid[i], 0x00000022u, out));
        CHECK(p.feed(valid[wireless::SIZE - 1], 0x00000022u, out) && out.seq == expected.seq);
        // 51 ms across wrap expires partial frame, and immediate 0xAA starts fresh frame.
        CHECK(!p.feed(valid[0], 0xFFFFFFF0u, out));
        CHECK(!p.feed(valid[1], 0x00000010u, out));
        bool got = false;
        for (unsigned i = 0; i < wireless::SIZE; ++i) {
            if (p.feed(valid[i], 0x00000023u, out)) got = true; // 51 ms elapsed -> expired & restarted!
        }
        CHECK(got && out.seq == expected.seq);
    }
    return 0;
}
'''
    _build_and_run(tmp_path, "wireless_wire_slide", harness, includes=[WIRE_INC])


def test_hid_net_config_wifi_retry_and_conformance_headers(tmp_path: Path) -> None:
    """Native coverage for net_config.h, wifi_retry.h, and conformance header parity."""
    harness = r'''
#include "net_config.h"
#include "wifi_retry.h"
#include "protocol_defs.h"
#include "stop_preemption.h"
#include <cstdio>
#include <cstdlib>

#define CHECK(expr) do { if(!(expr)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #expr); std::exit(1); } } while(false)

using namespace pockethid_net;

// Compile-time static_assert verification of net_config.h constexpr classification.
static_assert(static_ip_status("", "", "", "") == StaticIpStatus::Dhcp, "empty -> DHCP");
static_assert(static_ip_status("192.168.1.50", "192.168.1.1", "255.255.255.0", "") == StaticIpStatus::Static, "valid");
static_assert(static_ip_status("192.168.1.50", "192.168.1.1", "255.255.255.0", "1.1.1.1") == StaticIpStatus::Static, "dns");
static_assert(static_ip_status("192.168.01.50", "192.168.1.1", "255.255.255.0", "") == StaticIpStatus::BadAddress, "octal");
static_assert(static_ip_status("192.168.1.256", "192.168.1.1", "255.255.255.0", "") == StaticIpStatus::BadAddress, "256");
static_assert(static_ip_status("192.168.1.50", "192.168.1.1", "255.255.255.254", "") == StaticIpStatus::BadNetmask, "/31");
static_assert(static_ip_status("192.168.1.50", "192.168.1.1", "255.0.255.0", "") == StaticIpStatus::BadNetmask, "holes");
static_assert(static_ip_status("192.168.1.50", "192.168.2.1", "255.255.255.0", "") == StaticIpStatus::GatewayOffSubnet, "off");
static_assert(static_ip_status("192.168.1.0", "192.168.1.1", "255.255.255.0", "") == StaticIpStatus::ReservedHost, "net");
static_assert(static_ip_status("192.168.1.255", "192.168.1.1", "255.255.255.0", "") == StaticIpStatus::ReservedHost, "bcast");
static_assert(static_ip_status("192.168.1.1", "192.168.1.1", "255.255.255.0", "") == StaticIpStatus::ReservedHost, "same");
static_assert(static_ip_status("192.168.1.50", "192.168.1.1", "255.255.255.0", "bad") == StaticIpStatus::BadDns, "dns");
static_assert(dns_or_gateway("", "192.168.1.1") == 0xC0A80101u, "gw fallback");
static_assert(dns_or_gateway("9.9.9.9", "192.168.1.1") == 0x09090909u, "explicit dns");
static_assert(octet(0xC0A80132u, 0) == 192 && octet(0xC0A80132u, 3) == 50, "octets");

int main() {
    // wifi_retry.h state machine + 32-bit wraparound checks.
    auto state = wifi_retry_boot_state(0xFFFFFF00u);
    // Not due before 5000 ms quiet period across wrap.
    auto step = wifi_retry_step(state, false, StationEvent::Disconnected, 0xFFFFFF00u, 0x00001287u);
    CHECK(!step.reconnect && !step.link_up && !step.link_lost);
    // Due at exactly 5000 ms across wrap (0xFFFFFF00 + 5000 == 0x00001288).
    step = wifi_retry_step(step.next, false, StationEvent::Disconnected, 0xFFFFFF00u, 0x00001288u);
    CHECK(step.reconnect && !step.link_up && !step.link_lost);
    state = step.next;
    // Associated waiting for DHCP lease: respects 30 s grace, does not abort DHCP at 5 s.
    step = wifi_retry_step(state, false, StationEvent::Connected, 0x00001288u, 0x00001288u + 29999u);
    CHECK(!step.reconnect);
    step = wifi_retry_step(step.next, false, StationEvent::Connected, 0x00001288u, 0x00001288u + 30000u);
    CHECK(step.reconnect);
    // Rising edge sets link_up; falling edge sets link_lost and suppresses immediate reconnect.
    step = wifi_retry_step(step.next, true, StationEvent::Connected, 100000u, 100500u);
    CHECK(step.link_up && !step.link_lost && !step.reconnect);
    step = wifi_retry_step(step.next, false, StationEvent::Disconnected, 100500u, 106000u);
    CHECK(step.link_lost && !step.reconnect && step.next.last_attempt_ms == 106000u);
    // Still quiet for 4999 ms after link loss -> no reconnect yet; at 5000 ms -> reconnect.
    step = wifi_retry_step(step.next, false, StationEvent::Disconnected, 100500u, 110999u);
    CHECK(!step.reconnect);
    step = wifi_retry_step(step.next, false, StationEvent::Disconnected, 100500u, 111000u);
    CHECK(step.reconnect);

    // Conformance / stop_preemption checks.
    CHECK(get_ack_cmd(CMD_EMERGENCY_STOP) == 0x7F);
    CHECK(get_ack_cmd(CMD_PING) == 0x81);
    return 0;
}
'''
    _build_and_run(tmp_path, "hid_net_retry", harness, includes=[HID_INC])

    # Cross-check tests/conformance/{protocol_defs,stop_preemption}.h parity against firmware/esp32s3_hid/include/.
    outputs = {}
    for label, inc_dir in (("firmware", HID_INC), ("conformance", CONFORMANCE)):
        probe = r'''
#include "stop_preemption.h"
#include <cstdio>
int main() {
    uint8_t stop[10] = {SYNC_0, SYNC_1, 0x12, 0x34, CMD_EMERGENCY_STOP, 0, 0, 0, 0, 0};
    const uint32_t crc = crc32_ieee(stop, 6);
    stop[6] = uint8_t(crc >> 24); stop[7] = uint8_t(crc >> 16); stop[8] = uint8_t(crc >> 8); stop[9] = uint8_t(crc);
    uint8_t legacy[10] = {SYNC_0, SYNC_1, 0x00, 0x07, CMD_EMERGENCY_STOP_LEGACY, 0, 0, 0, 0, 0};
    const uint32_t lcrc = crc32_ieee(legacy, 6);
    legacy[6] = uint8_t(lcrc >> 24); legacy[7] = uint8_t(lcrc >> 16); legacy[8] = uint8_t(lcrc >> 8); legacy[9] = uint8_t(lcrc);
    std::printf("%u %u %u %u %u %u %u %u %u %u %u %u %u %u %u | %u %u %08x %d %d %d %u\n",
        unsigned(SYNC_0), unsigned(SYNC_1), unsigned(CMD_PING), unsigned(CMD_RELEASE_ALL),
        unsigned(CMD_EMERGENCY_STOP_LEGACY), unsigned(CMD_KEY_PRESS), unsigned(CMD_KEY_RELEASE),
        unsigned(CMD_KEY_TAP), unsigned(CMD_TYPE_TEXT), unsigned(CMD_MOUSE_MOVE_ABS),
        unsigned(CMD_MOUSE_BUTTON), unsigned(CMD_MOUSE_CLICK), unsigned(CMD_MOUSE_SCROLL),
        unsigned(CMD_MOUSE_MOVE_REL), unsigned(CMD_EMERGENCY_STOP),
        unsigned(pockethid_stop::kDatagramBytes), unsigned(pockethid_stop::kMinFrameBytes),
        unsigned(crc), int(pockethid_stop::is_stop_frame(stop, 10)),
        int(pockethid_stop::is_stop_frame(legacy, 10)), int(pockethid_stop::has_frame_header(stop, 10)),
        unsigned(pockethid_stop::frame_seq(stop)));
    return 0;
}
'''
        ran = _build_and_run(tmp_path, f"parity_{label}", probe, includes=[inc_dir])
        outputs[label] = ran.stdout.strip()
    assert outputs["firmware"] == outputs["conformance"]
