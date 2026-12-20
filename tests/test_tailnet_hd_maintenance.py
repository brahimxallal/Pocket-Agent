"""Execute the real D7 mode HTTP handler with synthetic transport/auth state."""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("flags,valid", [
    (["-DWK_D7_USB_MPS=700", "-DWK_D7_PACKET_TRACE=0"], True),
    (["-DWK_D7_USB_MPS=700"], False),
    (["-DWK_D7_USB_MPS=512", "-DWK_D7_PACKET_TRACE=0"], False),
    (["-DWK_D7_PACKET_TRACE=0"], False),
])
def test_combined_profile_compile_contract(tmp_path, flags, valid):
    """Exercise production preprocessor guards without the ESP SDK or private header."""
    src = ROOT / "firmware/esp32s3_capture/src"
    guards = (src / "d7_trial.h").read_text() + "\n"
    guards += (src / "tailnet.cpp").read_text().split("namespace {", 1)[0]
    guards = re.sub(r"(?m)^#(?:include|pragma)[^\n]*", "", guards)
    cpp = tmp_path / "guards.cpp"
    cpp.write_text(guards)
    compiler = shutil.which("g++")
    assert compiler
    result = subprocess.run(
        [compiler, "-E", "-x", "c++", "-DWK_TAILNET=1", "-DWK_D7_HD_TRIAL",
         "-DCONFIG_MBEDTLS_HAVE_TIME_DATE=1", "-DCONFIG_LWIP_HOOK_IP6_INPUT_CUSTOM=1",
         *flags, str(cpp)], capture_output=True, text=True, timeout=30,
    )
    assert (result.returncode == 0) == valid, result.stderr


@pytest.mark.parametrize("tailnet", [0, 1])
def test_d7_mode_maintenance_admission(tmp_path, tailnet):
    source = (ROOT / "firmware/esp32s3_capture/src/main.cpp").read_text()
    start = source.index("static esp_err_t d7_mode_handler(")
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += {"{": 1, "}": -1}.get(source[end], 0)
        end += 1
    handler = source[start:end]
    stub = r'''
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
using esp_err_t=int;
constexpr int ESP_OK=0;
struct httpd_req_t { int content_len=0; std::string status; };
static bool local=true, authorized=true;
static unsigned auth_calls=0, query_calls=0, mode_calls=0;
inline int httpd_req_to_sockfd(httpd_req_t*) { return 5; }
inline bool tailnet_maintenance_allowed(int) { return local; }
inline bool authenticate(httpd_req_t*) { ++auth_calls; return authorized; }
inline int error(httpd_req_t *r,const char *status,const char*) { r->status=status; return 0; }
inline int json_reply(httpd_req_t *r,const char*) { r->status="200 OK"; return 0; }
inline int httpd_req_get_url_query_str(httpd_req_t*,char *q,size_t n) {
    ++query_calls; snprintf(q,n,"width=1920&fps=10&raster=2"); return 0;
}
inline bool d7_request_mode(unsigned w,unsigned usb,unsigned raster) {
    ++mode_calls; return w==1920 && usb==10 && raster==2;
}
'''
    driver = r'''
static void check(bool okay,int line) {
    if(!okay) { fprintf(stderr,"Admission check failed at line %d\n",line); std::exit(1); }
}
#define CHECK(x) check(x,__LINE__)
int main() {
    httpd_req_t req;
    local=false;
    d7_mode_handler(&req);
#if WK_TAILNET
    CHECK(req.status=="403 Forbidden");
    CHECK(auth_calls==0 && query_calls==0 && mode_calls==0);
    authorized=false; d7_mode_handler(&req);
    CHECK(req.status=="403 Forbidden" && auth_calls==0 && mode_calls==0);
#else
    CHECK(req.status=="200 OK" && mode_calls==1);
#endif
    auth_calls=query_calls=mode_calls=0;
    local=true; authorized=false; d7_mode_handler(&req);
    CHECK(req.status=="401 Unauthorized" && auth_calls==1 && query_calls==0 && mode_calls==0);
    authorized=true; d7_mode_handler(&req);
    CHECK(req.status=="200 OK" && query_calls==1 && mode_calls==1);
    req.content_len=1; d7_mode_handler(&req);
    CHECK(req.status=="400 Bad Request" && query_calls==1 && mode_calls==1);
}
'''
    cpp = tmp_path / "mode.cpp"
    cpp.write_text(stub + handler + driver)
    binary = tmp_path / "mode.exe"
    compiler = shutil.which("g++")
    assert compiler
    built = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", f"-DWK_TAILNET={tailnet}",
         str(cpp), "-o", str(binary)], capture_output=True, text=True, timeout=60,
    )
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr
