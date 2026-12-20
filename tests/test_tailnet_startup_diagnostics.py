"""Run the actual startup prefix, state callback and status formatter with fake SDK calls."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

SRC = Path(__file__).resolve().parents[1] / "firmware/esp32s3_capture/src"


def _function(source, marker):
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += {"{": 1, "}": -1}.get(source[end], 0)
        end += 1
    return source[start:end]


@pytest.mark.parametrize("start_result", [0, 257])
def test_startup_result_and_bounded_status(tmp_path, start_result):
    source = (SRC / "tailnet.cpp").read_text()
    monitor = _function(source, "void monitor(").split("unsigned enroll_tries=0;", 1)[0] + "}"
    callback = _function(source, "void on_state(")
    formatter = _function(source, "void tailnet_status(")
    dns = _function(source, "bool dns_ready(") if "bool dns_ready(" in source else ""
    match = re.search(r"char tunnel\[(\d+)\]", (SRC / "main.cpp").read_text())
    assert match
    capacity = int(match[1])
    stubs = r'''
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <ctime>
constexpr int ESP_OK=0, ESP_IPADDR_TYPE_V4=0, ESP_NETIF_DNS_MAIN=0;
using esp_err_t=int;
struct esp_netif_t {};
struct esp_netif_dns_info_t { struct { int type=0; struct { struct { uint32_t addr=0; } ip4; } u_addr; } ip; };
inline esp_netif_t *esp_netif_get_handle_from_ifkey(const char*) { return reinterpret_cast<esp_netif_t*>(1); }
inline int esp_netif_get_dns_info(esp_netif_t*,int,esp_netif_dns_info_t *dns) { dns->ip.u_addr.ip4.addr=53; return 0; }
namespace tailnet { constexpr int64_t CLOCK_FLOOR=0; }
struct FakeGate {
    bool active=true;
    bool configured() { return true; }
    bool armed() { return active; }
    void disarm() { active=false; }
    uint32_t epoch() { return UINT32_MAX; }
} gate;
struct microlink_t {};
using microlink_state_t=int;
constexpr int ML_STATE_CONNECTED=4;
static microlink_t instance, *ml=&instance;
static std::atomic<bool> enrolled(false);
static std::atomic<unsigned> drops_tunnel(UINT32_MAX),drops_lan(UINT32_MAX),drops_ipv6(UINT32_MAX);
static std::atomic<unsigned> start_stage(2);
static std::atomic<int> start_error(0),last_state(-1);
namespace station_dns { inline std::atomic<int>& last_error() { static std::atomic<int> value(258); return value; } }
static bool task_deleted=false;
inline int microlink_start(microlink_t*) { return START_RESULT; }
inline bool microlink_is_connected(microlink_t*) { return false; }
inline bool ml_policy_authority_active() { return false; }
inline bool station_ready() { return true; }
inline void vTaskDelete(void*) { task_deleted=true; }
inline void vTaskDelay(int) {}
#define pdMS_TO_TICKS(value) (value)
inline const char *flag(bool value) { return value ? "true" : "false"; }
'''.replace("START_RESULT", str(start_result))
    driver = '''
int main() {
    monitor(nullptr);
    on_state(ml,2,nullptr);
    if(task_deleted!=SHOULD_DELETE || gate.active) return 1;
    char out[CAPACITY]; tailnet_status(out,sizeof(out));
    puts(out);
}
'''.replace("SHOULD_DELETE", "true" if start_result else "false").replace("CAPACITY", str(capacity))
    cpp = tmp_path / "startup.cpp"
    cpp.write_text(stubs + dns + monitor + callback + formatter + driver)
    compiler = shutil.which("g++")
    assert compiler
    binary = tmp_path / "startup.exe"
    result = subprocess.run([compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", str(cpp), "-o", str(binary)],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    status = json.loads(result.stdout)
    assert status["stage"] == (3 if start_result else 4)
    assert status["start_error"] == start_result
    assert status["state"] == 2
    assert status["dns"] is True and status["dns_error"] == 258
    assert status["armed"] is False and status["drops"]["ipv6"] == 2**32 - 1
