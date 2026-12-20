"""Timestamp-only capture classification; no USB, capture or device calls."""
from pathlib import Path
import json
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_capture_health_thresholds_and_recovery(tmp_path):
    compiler = shutil.which("g++")
    assert compiler, "Native C++ compiler required for capture health"
    binary = tmp_path / "capture-health.exe"
    built = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror",
         "-I", str(ROOT / "firmware/esp32s3_capture/src"),
         str(ROOT / "tests/capture_health.cpp"), "-o", str(binary)],
        capture_output=True, text=True, timeout=60,
    )
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("d7", [False, True, "policy", "tailnet", "policy_no_trace"])
def test_video_publication_lifecycle_and_status(tmp_path, d7):
    """Compile actual video.cpp with a synthetic settings header and fake USB/RTOS."""
    compiler = shutil.which("g++")
    assert compiler
    src = ROOT / "firmware/esp32s3_capture/src"
    for name in ("video.cpp", "video.h", "d7_trial.h", "d7_trial.cpp", "jpeg_geometry.h", "capture_health.h"):
        shutil.copyfile(src / name, tmp_path / name)
    # Never include the real settings header or any provisioning files.
    (tmp_path / "settings.h").write_text("#define WK_WIDTH 320\n#define WK_HEIGHT 180\n#define WK_FPS 10\n")
    (tmp_path / "fake.h").write_text(r'''
#pragma once
#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstdlib>
#include <map>
#include <string>
#include <cstring>
using esp_err_t=int;
constexpr int ESP_OK=0, ESP_FAIL=-1, ESP_ERR_NOT_FOUND=1, ESP_INTR_FLAG_LEVEL1=1;
constexpr int MALLOC_CAP_SPIRAM=1, MALLOC_CAP_8BIT=2;
constexpr int pdTRUE=1, pdPASS=1, portMAX_DELAY=-1;
#define configASSERT(x) assert(x)
#define ESP_ERROR_CHECK(x) assert((x)==0)
#define pdMS_TO_TICKS(x) (x)
static int64_t fake_now=0;
static bool fake_lock_available=true, fake_locked=false;
static void(*fake_lock_hook)()=nullptr;
static int fake_start_result=0;
static unsigned fake_usb_calls=0;
static unsigned fake_trace_allocations=0;
static void(*fake_delay_hook)()=nullptr;
static uint8_t fake_ram[65536]={}, fake_digest[32]={}, fake_report[8]={};
static bool fake_feature_failure=false;
using SemaphoreHandle_t=int;
inline int xSemaphoreCreateMutex() { return 1; }
inline int xSemaphoreTake(int,int timeout) {
    if(!fake_lock_available && !timeout) return 0;
    assert(!fake_locked); fake_locked=true;
    if(fake_lock_hook) fake_lock_hook();
    return 1;
}
inline void xSemaphoreGive(int) { assert(fake_locked); fake_locked=false; }
inline void vTaskDelay(int ms) {
    fake_now+=ms*1000;
    if(fake_delay_hook) fake_delay_hook();
}
inline int xTaskCreate(void(*)(void*),const char*,int,void*,int,void*) { return 1; }
inline int64_t esp_timer_get_time() { return fake_now; }
inline void *heap_caps_malloc(size_t n,int) {
    if(n==2*1024*1024) ++fake_trace_allocations;
    return malloc(n);
}
inline uint32_t esp_rom_crc32_le(uint32_t,const uint8_t*,uint32_t) { return 42; }
struct httpd_req_t {
    std::string status,body,wire;
    std::map<std::string,std::string> headers;
    size_t send_limit=SIZE_MAX, largest_send=0;
    unsigned send_calls=0, fail_call=0;
    int send_error=-1;
};
inline int httpd_send(httpd_req_t *r,const char *s,size_t n) {
    assert(!fake_locked);
    if(n>r->largest_send) r->largest_send=n;
    if(++r->send_calls==r->fail_call) return r->send_error;
    const size_t count=n<r->send_limit ? n : r->send_limit;
    r->wire.append(s,count);
    const auto end=r->wire.find("\r\n\r\n");
    if(end!=std::string::npos) {
        assert(r->wire.compare(0,17,"HTTP/1.1 200 OK\r\n")==0);
        size_t at=r->wire.find("\r\n")+2;
        while(at<end) {
            const auto colon=r->wire.find(": ",at), next=r->wire.find("\r\n",at);
            assert(colon<next);
            r->headers[r->wire.substr(at,colon-at)]=r->wire.substr(colon+2,next-colon-2);
            at=next+2;
        }
        r->body=r->wire.substr(end+4);
    }
    return int(count);
}
inline size_t httpd_req_get_url_query_len(httpd_req_t*) { return 0; }
inline int httpd_req_get_url_query_str(httpd_req_t*,char*,size_t) { return 1; }
inline int httpd_query_key_value(const char*,const char*,char*,size_t) { return 1; }
inline int httpd_resp_set_status(httpd_req_t *r,const char *s) { r->status=s; return 0; }
inline int httpd_resp_set_hdr(httpd_req_t *r,const char *k,const char *v) { r->headers[k]=v; return 0; }
inline int httpd_resp_set_type(httpd_req_t*,const char*) { return 0; }
inline int httpd_resp_sendstr(httpd_req_t *r,const char *s) { r->body=s; return 0; }
inline int httpd_resp_send(httpd_req_t *r,const char *s,size_t n) { r->body.assign(s,n); return 0; }
constexpr int UVC_VS_FORMAT_MJPEG=1, UVC_HOST_DEVICE_DISCONNECTED=2;
constexpr int UVC_HOST_FRAME_BUFFER_OVERFLOW=3, UVC_HOST_FRAME_BUFFER_UNDERFLOW=4;
constexpr int UVC_HOST_DRIVER_EVENT_DEVICE_CONNECTED=5, USB_HOST_LIB_EVENT_FLAGS_NO_CLIENTS=1;
using uvc_host_stream_hdl_t=void*;
struct uvc_host_stream_format_t { int format=0; unsigned h_res=0,v_res=0; float fps=0; };
struct uvc_host_frame_t { uvc_host_stream_format_t vs_format; uint8_t *data=nullptr; size_t data_len=0; };
struct uvc_host_frame_info_t { int format=0; unsigned h_res=0,v_res=0; uint32_t default_interval=0; };
struct uvc_host_stream_event_data_t { int type=0; };
struct uvc_host_driver_event_data_t { int type=0; struct { uint8_t dev_addr=0,uvc_stream_index=0; } device_connected; };
struct uvc_host_stream_config_t {
    struct { int vid=0,pid=0; } usb;
    void(*event_cb)(const uvc_host_stream_event_data_t*,void*)=nullptr;
    bool(*frame_cb)(const uvc_host_frame_t*,void*)=nullptr;
    void *user_ctx=nullptr; uvc_host_stream_format_t vs_format;
    struct { unsigned number_of_frame_buffers=0,frame_size=0,frame_heap_caps=0,number_of_urbs=0,urb_size=0; } advanced;
};
struct usb_host_config_t { int intr_flags=0; };
struct uvc_host_driver_config_t {
    int driver_task_stack_size=0,driver_task_priority=0,xCoreID=0; bool create_background_task=false;
    void(*event_cb)(const uvc_host_driver_event_data_t*,void*)=nullptr;
};
inline int usb_call() { assert(!fake_locked); ++fake_usb_calls; return 0; }
inline int uvc_host_get_frame_list(uint8_t,uint8_t,uvc_host_frame_info_t(*)[16],size_t *n) { *n=0; return usb_call(); }
inline int uvc_host_stream_open(uvc_host_stream_config_t*,int,uvc_host_stream_hdl_t *s) { *s=reinterpret_cast<void*>(1); return usb_call(); }
inline int uvc_host_stream_start(uvc_host_stream_hdl_t) { usb_call(); return fake_start_result; }
inline int uvc_host_stream_close(uvc_host_stream_hdl_t) { return usb_call(); }
inline int usb_host_lib_handle_events(int,uint32_t*) { return usb_call(); }
inline int usb_host_device_free_all() { return usb_call(); }
inline int usb_host_install(usb_host_config_t*) { return usb_call(); }
inline int uvc_host_install(uvc_host_driver_config_t*) { return usb_call(); }
struct usb_transfer_t;
using usb_transfer_cb_t=void(*)(usb_transfer_t*);
struct usb_transfer_t {
    int num_isoc_packets=0; unsigned bEndpointAddress=0;
    usb_transfer_cb_t callback=nullptr; uint8_t *data_buffer=nullptr; size_t data_buffer_size=0;
    struct { int actual_num_bytes=0,num_bytes=0,status=0; } isoc_packet_desc[1];
};
constexpr int USB_TRANSFER_STATUS_COMPLETED=0;
inline int mbedtls_sha256(const uint8_t*,size_t,uint8_t *out,int) { memcpy(out,fake_digest,32); return 0; }
inline int uvc_host_stream_format_select(uvc_host_stream_hdl_t,uvc_host_stream_format_t*) { return usb_call(); }
inline int uvc_host_stream_stop(uvc_host_stream_hdl_t) { return usb_call(); }
inline int uvc_host_stream_send_custom_request(uvc_host_stream_hdl_t,int type,int,int,int,int,uint8_t *report) {
    usb_call(); if(fake_feature_failure) return 1;
    if(type==0x21) {
        memcpy(fake_report,report,8);
        if(report[0]==0xb6) fake_ram[(unsigned(report[1])<<8)|report[2]]=report[3];
    } else {
        memcpy(report,fake_report,8);
        if(report[0]==0xb5) report[3]=fake_ram[(unsigned(report[1])<<8)|report[2]];
    }
    return 0;
}
''')
    for name in ("esp_http_server.h", "esp_heap_caps.h", "esp_timer.h", "esp_rom_crc.h",
                 "freertos/FreeRTOS.h", "freertos/task.h", "freertos/semphr.h", "usb/usb_host.h", "usb/uvc_host.h",
                 "mbedtls/sha256.h"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#include "fake.h"\n')
    binary = tmp_path / "video-health.exe"
    built = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror",
         "-DWK_D7_POLICY_TEST" if str(d7).startswith("policy") else
         "-DWK_HD_TAILNET_TEST" if d7 == "tailnet" else "-DWK_VIDEO_TEST",
         *(["-DWK_D7_PACKET_TRACE=0"] if d7 in ("tailnet", "policy_no_trace") else []),
         *(["-DWK_TAILNET=1"] if d7 in ("tailnet", "policy_no_trace") else []),
         *(["-DWK_D7_HD_TRIAL"] if d7 else []), "-I", str(tmp_path),
         "-I", str(ROOT / "firmware/wireless_common"),
         str(ROOT / "tests/capture_health.cpp"), "-o", str(binary)],
        capture_output=True, text=True, timeout=60,
    )
    assert built.returncode == 0, built.stderr
    result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr
    if str(d7).startswith("policy"):
        status = json.loads(result.stdout)["d7"]
        assert status["packets"] == (1 if d7 == "policy_no_trace" else 0xffffffff)
        if d7 == "policy_no_trace":
            assert status["payload_bytes"] == 2 and status["trace_bytes"] == 0
        return
    if d7 == "tailnet":
        result = json.loads(result.stdout)
        assert result["hd_cases_passed"] is True
        assert result["status"]["hd_available"] is True and result["status"]["width"] == 1920
        assert len(result["status"]["formats_first_16"][0]) == 4091
        return
    status = json.loads(result.stdout)
    assert status["capture_epoch"] > 1 and status["streaming"] is True
    assert len(status["formats_first_16"][0]) == 4091
