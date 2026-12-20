"""Pinned vendor integrity and the actual STUN resolver with a fake DNS boundary."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

VENDOR = Path(__file__).resolve().parents[1] / "firmware/esp32s3_capture/tailnet/microlink"
COMPONENT = VENDOR / "components/microlink"


def test_pinned_vendor_integrity_and_notices():
    manifest = json.loads((VENDOR / "PROVENANCE.json").read_text())
    assert manifest["commit"] == "4436a3e12aafe9012e65a032767d05cec5942f68"
    assert manifest["license"] == "GPL-3.0-only with ESP-IDF linking permission"
    paths = {record["path"] for record in manifest["files"]}
    actual = {path.relative_to(VENDOR).as_posix() for path in VENDOR.rglob("*") if path.is_file()}
    assert actual == paths | {".gitattributes", "POCKET-CHANGES.md", "PROVENANCE.json"}
    assert {"LICENSE", "NOTICE.md", "LICENSE-EXCEPTION.md", "LICENSES/MicroLink-MIT.txt",
            "components/microlink/components/wireguard_lwip/LICENSE"} <= paths
    for record in manifest["files"]:
        data = (VENDOR / record["path"]).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        assert digest == record["sha256"], record["path"]
        if not record["modified"]:
            assert digest == record["upstream_sha256"], record["path"]
            assert hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest() == record["upstream_git_blob"]


@pytest.fixture(scope="module")
def resolver(tmp_path_factory):
    compiler = shutil.which("g++")
    assert compiler, "Native compiler required for the resolver privacy boundary"
    folder = tmp_path_factory.mktemp("tailnet-stun")
    # Compile the entire resolver function verbatim. Its SDK/network boundary is
    # replaced, not its implementation. The full ESP build separately checks the
    # complete translation unit and real SDK types; this test sends no packets.
    source = (COMPONENT / "src/ml_stun.c").read_text(encoding="utf-8")
    start = source.index("esp_err_t ml_stun_resolve_servers(")
    finish = source.index("\n}\n", start) + 3
    function = source[start:finish]
    header = (COMPONENT / "include/microlink_internal.h").read_text(encoding="utf-8")
    constants = "\n".join(re.findall(r"^#define ML_STUN_(?:PRIMARY|FALLBACK)_(?:HOST|PORT)\s+[^\n]+", header, re.M))
    harness = r'''
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#define ESP_LOGI(...) do {} while(0)
#define ESP_LOGW(...) do {} while(0)
#define AF_UNSPEC 0
#define AF_INET 2
#define AF_INET6 10
#define SOCK_DGRAM 2
#define ML_DERP_REGION 9
#define ESP_OK 0
#define ESP_FAIL -1
using esp_err_t = int;
struct sockaddr_in { struct { uint32_t s_addr; } sin_addr; };
struct sockaddr_in6 { uint8_t sin6_addr[16]; };
struct addrinfo { int ai_family; int ai_socktype; void *ai_addr; };
struct Node { char hostname[64]; int stun_port; char ipv4[32]; };
struct Region { int region_id; int node_count; Node nodes[1]; };
struct microlink_t {
    int derp_region_count=0, derp_home_region=0;
    Region derp_regions[1]{};
    uint32_t stun_primary_ip=0, stun_fallback_ip=0;
    uint8_t stun_primary_ip6[16]{};
};
static std::vector<std::string> dns;
static bool fail_primary=false;
static uint32_t ntohl(uint32_t value) { return value; }
static void microlink_ip_to_str(uint32_t, char *out) { out[0]=0; }
static int ml_getaddrinfo(const char *host,const char *,const addrinfo *,addrinfo **out) {
    dns.emplace_back(host);
    if(fail_primary && std::string(host).find("tailscale.com")!=std::string::npos) { *out=nullptr; return -1; }
    static sockaddr_in address{{0x01020304}};
    static addrinfo result{AF_INET,SOCK_DGRAM,&address};
    *out=&result; return 0;
}
static void ml_freeaddrinfo(addrinfo *) {}
'''
    main = r'''
int main(int argc,char **argv) {
    if(argc!=2) return 2;
    microlink_t client;
    std::string scenario=argv[1];
    fail_primary=scenario=="unavailable";
    if(scenario=="cached") client.stun_primary_ip=0x01020304;
    int result=ml_stun_resolve_servers(&client);
    for(const auto &host:dns) if(host!="derp9.tailscale.com") {
        std::puts("unapproved DNS destination requested"); return 1;
    }
    if(client.stun_fallback_ip!=0) return 3;
    if(scenario=="cached") return dns.empty() && result==ESP_OK ? 0:4;
    return dns.size()==1 && result==(fail_primary?ESP_FAIL:ESP_OK) ? 0:5;
}
'''
    code = folder / "resolver.cpp"
    code.write_text(harness + constants + "\n" + function + "\n" + main, encoding="utf-8")
    binary = folder / "resolver.exe"
    built = subprocess.run([compiler, "-std=c++20", "-Wall", "-Wextra", str(code), "-o", str(binary)],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    return binary


@pytest.mark.parametrize("scenario", ["available", "unavailable", "cached"])
def test_stun_uses_only_approved_tailscale_discovery(resolver, scenario):
    result = subprocess.run([str(resolver), scenario], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr
