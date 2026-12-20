#include "video.h"
#include "d7_trial.h"
#include "capture_health.h"
#ifdef WK_D7_HD_TRIAL
#include "jpeg_geometry.h"
static std::atomic<unsigned> hd_frames(0);
#endif
#include "settings.h"
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "esp_rom_crc.h"
#include "wireless_wire.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "usb/usb_host.h"
#include "usb/uvc_host.h"

static const size_t LIMIT=512*1024;
static uint8_t *latest, *outgoing;
static size_t length=0;
static uint64_t frame_id=0;
static std::atomic<uint64_t> published_id(0);
static wireless::FrameHistory history;
uint64_t video_frame_id() { return published_id.load(); }
static uint64_t delivered_id=0;
static int64_t frame_at=0;
static SemaphoreHandle_t mutex;
static std::atomic<unsigned> received(0), dropped(0), superseded(0), errors(0), width(0), height(0);
// Keep VGA bootstrap frames internally for D7 negotiation, but never serve them
// as usable capture in the combined HD profile. Called under the frame mutex.
static bool capture_mode_ready() {
#if WK_TAILNET && defined(WK_D7_HD_TRIAL)
    return length && d7_hd_active() && !d7_mode_pending() && d7_expected_frame(width.load(),height.load());
#else
    return true;
#endif
}
static std::atomic<bool> disconnected(false), stream_open(false), reconfiguring(false);
// An integer token is never dereferenced or freed. Late callbacks cannot access
// a dead stack/heap user_ctx, or match a new handle. Exhaustion fails closed.
static std::atomic<uintptr_t> callback_token(0);
static uintptr_t next_token=0;
static std::atomic<uint64_t> capture_epoch(0);
static uint64_t frames_published=0;
static int64_t opened_at=0;
static unsigned callbacks_since_publication=0;
static capture::Supervisor supervisor;
static std::atomic<unsigned> discovery(0);
static std::atomic<int> last_error(0);
static uvc_host_stream_hdl_t stream=nullptr;
static char formats[4096]="[]";
extern const char *wireless_boot_id();

// All helpers below require mutex, except the camera-only reconfiguration API.
static void invalidate() {
    ++capture_epoch; length=0; frame_at=0; width=0; height=0;
    callbacks_since_publication=received.load(); history.clear();
    supervisor.was_stalled=false; // A new lifecycle is not spontaneous recovery.
}
static capture::Sample health_sample() {
    capture::Sample sample;
    sample.now_us=esp_timer_get_time(); sample.opened_at=opened_at;
    sample.published_at=frame_at; sample.open=stream_open;
    sample.reconfiguring=reconfiguring; sample.gone_seen=disconnected;
    // received includes malformed frames and frames dropped for mutex contention.
    sample.callbacks_since_publication=received.load()-callbacks_since_publication;
    return sample;
}
void video_reconfigure(bool active) {
    xSemaphoreTake(mutex,portMAX_DELAY);
    if(active && !reconfiguring) invalidate();
    if(!active && reconfiguring) opened_at=esp_timer_get_time();
    reconfiguring=active;
    supervisor.tick(health_sample());
    xSemaphoreGive(mutex);
}
void video_health_tick() {
    xSemaphoreTake(mutex,portMAX_DELAY);
    supervisor.tick(health_sample());
    xSemaphoreGive(mutex);
}
static bool current_callback(void *context) {
    const uintptr_t token=reinterpret_cast<uintptr_t>(context);
    return token && token==callback_token.load() && !disconnected;
}
static bool on_frame(const uvc_host_frame_t *frame,void *context) {
    const uint64_t epoch=capture_epoch.load();
    if(!current_callback(context) || reconfiguring) return true;
    ++received;
    if(frame->vs_format.format!=UVC_VS_FORMAT_MJPEG || frame->data_len<4 || frame->data_len>LIMIT ||
       frame->data[0]!=0xff || frame->data[1]!=0xd8 ||
       frame->data[frame->data_len-2]!=0xff || frame->data[frame->data_len-1]!=0xd9) { ++dropped; return true; }
    if(xSemaphoreTake(mutex,0)!=pdTRUE) { ++dropped; return true; }
    if(!current_callback(context) || reconfiguring || epoch!=capture_epoch.load()) {
        xSemaphoreGive(mutex); return true;
    }
#ifdef WK_D7_HD_TRIAL
    unsigned w=0,h=0;
    if (!jpeg_geometry(frame->data,frame->data_len,w,h)) {
        ++dropped; xSemaphoreGive(mutex); return true;
    }
    width=w; height=h;
    if (d7_expected_frame(w,h)) ++hd_frames;
#else
    width=frame->vs_format.h_res; height=frame->vs_format.v_res;
#endif
    if(length && delivered_id<frame_id) ++superseded;
    memcpy(latest,frame->data,frame->data_len); length=frame->data_len;
    const uint32_t crc=esp_rom_crc32_le(0,latest,uint32_t(length));
    frame_at=esp_timer_get_time();
    history.push(length,crc,frame_at); frame_id=history.recent().id; published_id=frame_id;
    ++frames_published; callbacks_since_publication=received.load();
    xSemaphoreGive(mutex);
    return true; // compressed bytes copied; no decoding on S3
}
static void on_stream_event(const uvc_host_stream_event_data_t *e,void *context) {
    if(!current_callback(context)) return;
    if(e->type==UVC_HOST_DEVICE_DISCONNECTED) { disconnected=true; stream_open=false; }
    else if(e->type==UVC_HOST_FRAME_BUFFER_OVERFLOW || e->type==UVC_HOST_FRAME_BUFFER_UNDERFLOW) ++dropped;
    else ++errors;
}
static void on_device(const uvc_host_driver_event_data_t *e,void *) {
    // Only queue discovery here; all UVC API calls belong to camera_task.
    if(e->type!=UVC_HOST_DRIVER_EVENT_DEVICE_CONNECTED) return;
    discovery=(unsigned(e->device_connected.dev_addr)<<8)|e->device_connected.uvc_stream_index;
}
static void discover_formats(unsigned device) {
    uvc_host_frame_info_t info[16]={}; size_t n=16;
    esp_err_t result=uvc_host_get_frame_list(device>>8,device&255, &info, &n);
    if(result!=ESP_OK) { ++errors; return; }
    char list[4096]; size_t at=0; list[at++]='[';
    for(size_t i=0;i<n && i<16;i++) {
        int count=snprintf(list+at,sizeof(list)-at,
            "%s{\"format\":%d,\"width\":%u,\"height\":%u,\"default_interval_100ns\":%lu}",
            i?",":"",int(info[i].format),info[i].h_res,info[i].v_res,(unsigned long)info[i].default_interval);
        if(count<0 || size_t(count)>=sizeof(list)-at-2) break;
        at+=size_t(count);
    }
    list[at++]=']'; list[at]=0;
    xSemaphoreTake(mutex,portMAX_DELAY); memcpy(formats,list,at+1); xSemaphoreGive(mutex);
}
static void host_task(void *) {
    for(;;) {
        uint32_t flags=0; usb_host_lib_handle_events(portMAX_DELAY,&flags);
        if(flags & USB_HOST_LIB_EVENT_FLAGS_NO_CLIENTS) usb_host_device_free_all();
    }
}
static void camera_step() {
    if(disconnected.load()) {
        callback_token=0; stream_open=false;
        xSemaphoreTake(mutex,portMAX_DELAY);
        invalidate(); strcpy(formats,"[]");
        xSemaphoreGive(mutex);
        // Close only after DEVICE_DISCONNECTED returned the USB transfers.
        if(stream) { uvc_host_stream_close(stream); stream=nullptr; }
        disconnected=false;
    }
    const unsigned device=discovery.exchange(0);
    if(device) discover_formats(device);
    if(!stream && next_token<UINTPTR_MAX) {
        uvc_host_stream_config_t cfg={};
#ifdef WK_D7_HD_TRIAL
        cfg.usb.vid=0x345f; cfg.usb.pid=0x2109;
#endif
        cfg.event_cb=on_stream_event; cfg.frame_cb=on_frame;
        callback_token=++next_token;
        cfg.user_ctx=reinterpret_cast<void*>(next_token);
        cfg.vs_format.h_res=WK_WIDTH; cfg.vs_format.v_res=WK_HEIGHT;
        cfg.vs_format.fps=WK_FPS; cfg.vs_format.format=UVC_VS_FORMAT_MJPEG;
        cfg.advanced.number_of_frame_buffers=3; cfg.advanced.frame_size=LIMIT;
        cfg.advanced.frame_heap_caps=MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT;
        cfg.advanced.number_of_urbs=3; cfg.advanced.urb_size=0;
        esp_err_t result=uvc_host_stream_open(&cfg,1000,&stream);
        if(result==ESP_OK) {
            xSemaphoreTake(mutex,portMAX_DELAY);
            invalidate(); opened_at=esp_timer_get_time(); stream_open=!disconnected.load();
            xSemaphoreGive(mutex);
            result=uvc_host_stream_start(stream);
            // A failed start may already have submitted transfers. Keep the
            // handle until device-gone; never close/reopen a potential wedge.
        } else {
            callback_token=0; stream=nullptr;
        }
        last_error=result;
    }
#ifdef WK_D7_HD_TRIAL
    xSemaphoreTake(mutex,portMAX_DELAY);
    const bool ready=history.count>=3;
    xSemaphoreGive(mutex);
    if (stream && stream_open && !disconnected && d7_mode_pending() && ready) {
        d7_test_stream(stream,hd_frames,disconnected);
    }
#endif
    video_health_tick();
}
static void camera_task(void *) {
    for(;;) {
        camera_step();
        vTaskDelay(pdMS_TO_TICKS(250));
    }
}
void video_init() {
    mutex=xSemaphoreCreateMutex(); configASSERT(mutex);
    latest=(uint8_t*)heap_caps_malloc(LIMIT,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
    outgoing=(uint8_t*)heap_caps_malloc(LIMIT,MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
    configASSERT(latest && outgoing);
    usb_host_config_t host={}; host.intr_flags=ESP_INTR_FLAG_LEVEL1;
#ifdef WK_D7_USB_MPS
    // The D7 uses isochronous IN and control transfers. Reserve 80 bytes
    // for non-periodic OUT and 720 bytes for RX, including packet status.
    // No periodic OUT endpoints are claimed by this capture profile.
    static_assert(WK_D7_USB_MPS <= 700);
    host.fifo_settings_custom.rx_fifo_lines=180;
    host.fifo_settings_custom.nptx_fifo_lines=20;
    host.fifo_settings_custom.ptx_fifo_lines=0;
#endif
    ESP_ERROR_CHECK(usb_host_install(&host));
    configASSERT(xTaskCreate(host_task,"usb-events",4096,nullptr,5,nullptr)==pdPASS);
    uvc_host_driver_config_t cfg={}; cfg.driver_task_stack_size=12288;
    cfg.driver_task_priority=5; cfg.xCoreID=1; cfg.create_background_task=true; cfg.event_cb=on_device;
    ESP_ERROR_CHECK(uvc_host_install(&cfg));
    configASSERT(xTaskCreate(camera_task,"uvc-open",6144,nullptr,4,nullptr)==pdPASS);
}
#if WK_TAILNET
// The public send API keeps the HTTPS session's TLS override. Unlike
// httpd_resp_send, it lets us send all headers in one TLS write instead of
// four tiny writes per field. Never restart a partially sent response.
static esp_err_t send_frame_bytes(httpd_req_t *req,const char *bytes,size_t remaining) {
    while(remaining) {
        // Leave room for TLS overhead within three typical tailnet TCP
        // segments; 4096-byte records otherwise add a small fourth packet.
        // This is a batching choice, never a change to the JPEG or TLS limits.
        const size_t amount=remaining>3600 ? 3600 : remaining;
        const int sent=httpd_send(req,bytes,amount);
        if(sent<=0 || size_t(sent)>amount) return ESP_FAIL;
        bytes+=sent; remaining-=size_t(sent);
    }
    return ESP_OK;
}
#endif
static bool parse_u64_decimal(const char *text,uint64_t &out) {
    if(!text || text[0]<'0' || text[0]>'9') return false;
    uint64_t value=0;
    for(const char *p=text;*p;++p) {
        if(*p<'0' || *p>'9') return false;
        const uint64_t digit=uint64_t(*p-'0');
        if(value>(UINT64_MAX-digit)/10) return false;
        value=value*10+digit;
    }
    out=value; return true;
}
esp_err_t video_snapshot(httpd_req_t *req) {
    char query[128]={}, after_text[24]={}, boot[40]={}, gap_text[24]={}; uint64_t after=0;
    unsigned gap=0; bool barrier=false;
    if(httpd_req_get_url_query_len(req)>=sizeof(query)) {
        httpd_resp_set_status(req,"400 Bad Request"); return httpd_resp_sendstr(req,"Invalid frame query");
    }
    if(httpd_req_get_url_query_str(req,query,sizeof(query))==ESP_OK) {
        const esp_err_t after_found=httpd_query_key_value(query,"after",after_text,sizeof(after_text));
        if(after_found==ESP_OK) {
            if(!parse_u64_decimal(after_text,after)) {
                httpd_resp_set_status(req,"400 Bad Request"); return httpd_resp_sendstr(req,"Invalid after");
            }
        } else if(after_found!=ESP_ERR_NOT_FOUND) {
            httpd_resp_set_status(req,"400 Bad Request"); return httpd_resp_sendstr(req,"Invalid after");
        }
        httpd_query_key_value(query,"boot",boot,sizeof(boot));
        const esp_err_t found=httpd_query_key_value(query,"min_input_age_ms",gap_text,sizeof(gap_text));
        if(found==ESP_OK) {
            uint64_t n=0;
            if(!parse_u64_decimal(gap_text,n) || n>2000) {
                httpd_resp_set_status(req,"400 Bad Request"); return httpd_resp_sendstr(req,"Invalid min_input_age_ms");
            }
            gap=unsigned(n); barrier=true;
        } else if(found!=ESP_ERR_NOT_FOUND) {
            httpd_resp_set_status(req,"400 Bad Request"); return httpd_resp_sendstr(req,"Invalid min_input_age_ms");
        }
    }
    if(strcmp(boot,wireless_boot_id())) after=0;
    // Wait for the next frame at a polling boundary; never relabel a cached one.
    const int64_t deadline=esp_timer_get_time()+450000;
    while(esp_timer_get_time()<deadline) {
        xSemaphoreTake(mutex,portMAX_DELAY);
#if WK_TAILNET && defined(WK_D7_HD_TRIAL)
        const bool can_wait=d7_hd_active() && !d7_mode_pending();
#else
        const bool can_wait=true;
#endif
        const bool waiting=can_wait && stream_open && !disconnected && !reconfiguring && (!length || !capture_mode_ready() || frame_id<=after ||
            (barrier && !wireless::frame_after_input(frame_at,wireless_input_at(),gap)));
        xSemaphoreGive(mutex);
        if(!waiting) break;
        vTaskDelay(pdMS_TO_TICKS(10));
    }
    xSemaphoreTake(mutex,portMAX_DELAY);
    const int64_t input_at=wireless_input_at(), now=esp_timer_get_time();
    const int64_t age=capture::age_us(now,frame_at)/1000;
    const size_t size=length; const uint64_t id=frame_id;
    const wireless::FrameRecord metadata=history.recent();
    const bool mode_ready=capture_mode_ready();
    if(!stream_open || disconnected || reconfiguring || !mode_ready || !size || capture::age_us(now,frame_at)>500000 || id<=after ||
       (barrier && !wireless::frame_after_input(frame_at,input_at,gap))) {
        const bool hd_unavailable=stream_open && !disconnected && !reconfiguring && size && !mode_ready;
        xSemaphoreGive(mutex);
        httpd_resp_set_status(req,"503 Service Unavailable");
        return httpd_resp_sendstr(req,hd_unavailable ? "Capture is not in the required HD mode" : "Video stale, unavailable, or no new frame");
    }
    const uint64_t epoch=capture_epoch;
    memcpy(outgoing,latest,size); delivered_id=id; xSemaphoreGive(mutex);
#if WK_TAILNET
    // Fixed numeric metadata plus the locally generated boot ID; no request
    // text enters this header. Build it completely before sending any bytes.
    char header[640];
    const int n=snprintf(header,sizeof(header),
        "HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\nContent-Length: %u\r\n"
        "Cache-Control: no-store\r\nX-Frame-Id: %llu\r\nX-Capture-Epoch: %llu\r\n"
        "X-Frame-Age-Ms: %lld\r\nX-Boot-Id: %s\r\nX-Frame-Crc: %08lx\r\n"
        "X-Frame-Stable: %lu\r\nX-Input-Age-Ms: %lld\r\n\r\n",
        unsigned(size),(unsigned long long)id,(unsigned long long)epoch,
        (long long)age,wireless_boot_id(),(unsigned long)metadata.crc,
        (unsigned long)metadata.stable,(long long)wireless::input_age_ms(now,input_at));
    if(n<0 || size_t(n)>=sizeof(header)) return ESP_FAIL;
    if(send_frame_bytes(req,header,size_t(n))!=ESP_OK) return ESP_FAIL;
    return send_frame_bytes(req,reinterpret_cast<const char*>(outgoing),size);
#else
    char text[32]; snprintf(text,sizeof(text),"%llu",(unsigned long long)id);
    httpd_resp_set_hdr(req,"X-Frame-Id",text);
    char epoch_text[32]; snprintf(epoch_text,sizeof(epoch_text),"%llu",(unsigned long long)epoch);
    httpd_resp_set_hdr(req,"X-Capture-Epoch",epoch_text);
    char age_text[32]; snprintf(age_text,sizeof(age_text),"%lld",(long long)age);
    httpd_resp_set_hdr(req,"X-Frame-Age-Ms",age_text);
    httpd_resp_set_hdr(req,"X-Boot-Id",wireless_boot_id());
    char crc_text[9], stable_text[16], input_text[32];
    snprintf(crc_text,sizeof(crc_text),"%08lx",(unsigned long)metadata.crc);
    snprintf(stable_text,sizeof(stable_text),"%lu",(unsigned long)metadata.stable);
    snprintf(input_text,sizeof(input_text),"%lld",(long long)wireless::input_age_ms(now,input_at));
    httpd_resp_set_hdr(req,"X-Frame-Crc",crc_text);
    httpd_resp_set_hdr(req,"X-Frame-Stable",stable_text);
    httpd_resp_set_hdr(req,"X-Input-Age-Ms",input_text);
    httpd_resp_set_type(req,"image/jpeg");
    return httpd_resp_send(req,(char*)outgoing,size);
#endif
}
static bool format_video_metadata(char *out,size_t cap,const char *boot,uint64_t epoch,
                                  int64_t now,int64_t input_at,const wireless::FrameHistory &hist) {
    if(!out || !cap || !boot) return false;
    const wireless::FrameRecord &frame=hist.recent();
    size_t at=0;
    int n=snprintf(out,cap,"{\"boot_id\":\"%s\",\"capture_epoch\":%llu,\"id\":%llu,\"age_ms\":%lld,\"size\":%u,"
        "\"crc\":\"%08lx\",\"stable\":%lu,\"input_age_ms\":%lld,\"interval_ms\":%lld,\"history\":[",
        boot,(unsigned long long)epoch,(unsigned long long)frame.id,
        (long long)(capture::age_us(now,frame.at)/1000),unsigned(frame.size),
        (unsigned long)frame.crc,(unsigned long)frame.stable,(long long)wireless::input_age_ms(now,input_at),
        (long long)hist.interval_ms());
    if(n<0 || size_t(n)>=cap) return false;
    at=size_t(n);
    for(unsigned i=hist.count;i>0;--i) {
        const wireless::FrameRecord &old=hist.recent(i-1);
        n=snprintf(out+at,cap-at,"%s[%llu,%u,\"%08lx\",%lld]",i==hist.count ? "" : ",",
            (unsigned long long)old.id,unsigned(old.size),(unsigned long)old.crc,
            (long long)(capture::age_us(now,old.at)/1000));
        if(n<0 || size_t(n)>=cap-at) return false;
        at+=size_t(n);
    }
    n=snprintf(out+at,cap-at,"]}");
    return n>=0 && size_t(n)<cap-at;
}
esp_err_t video_metadata(httpd_req_t *req) {
    char out[1400];
    xSemaphoreTake(mutex,portMAX_DELAY);
    const int64_t input_at=wireless_input_at(), now=esp_timer_get_time();
    const wireless::FrameRecord frame=history.recent();
    const bool mode_ready=capture_mode_ready();
    if(!stream_open || disconnected || reconfiguring || !mode_ready || !length || capture::age_us(now,frame.at)>500000) {
        const bool hd_unavailable=stream_open && !disconnected && !reconfiguring && length && !mode_ready;
        xSemaphoreGive(mutex); httpd_resp_set_status(req,"503 Service Unavailable");
        return httpd_resp_sendstr(req,hd_unavailable ? "Capture is not in the required HD mode" : "Video stale or unavailable");
    }
    const bool ok=format_video_metadata(out,sizeof(out),wireless_boot_id(),capture_epoch,now,input_at,history);
    xSemaphoreGive(mutex);
    if(!ok) {
        httpd_resp_set_status(req,"500 Internal Server Error");
        return httpd_resp_sendstr(req,"Video metadata overflow");
    }
    httpd_resp_set_type(req,"application/json"); return httpd_resp_sendstr(req,out);
}
void video_status(char *out,size_t cap) {
    char trial[640]="";
#ifdef WK_D7_HD_TRIAL
    d7_status(trial,sizeof(trial));
#endif
    xSemaphoreTake(mutex,portMAX_DELAY);
    // Snapshot classifier copy: HTTP never mutates supervisor/lifecycle state.
    capture::Supervisor snapshot=supervisor;
    const capture::Health health=snapshot.tick(health_sample());
    const bool mode_ready=capture_mode_ready();
#if WK_TAILNET && defined(WK_D7_HD_TRIAL)
    const char *hd=mode_ready ? ",\"hd_available\":true" : ",\"hd_available\":false";
#else
    const char *hd="";
#endif
    const int n=snprintf(out,cap,"{\"streaming\":%s,\"stream_open\":%s,\"state\":\"%s\",\"stall_cause\":\"%s\","
        "\"capture_epoch\":%llu,\"open_age_ms\":%lld,\"frames_published\":%llu,\"recoveries\":0,"
        "\"self_recoveries\":%llu,\"auto_recovery\":\"off\",\"width\":%u,\"height\":%u,\"frames_received\":%u,"
        "\"frames_dropped\":%u,\"frames_superseded\":%u,\"usb_errors\":%u,\"frame_bytes\":%u,\"frame_age_ms\":%lld,"
        "\"last_open_error\":%d,\"formats_first_16\":%s%s%s}",
        health.fresh && mode_ready?"true":"false",stream_open?"true":"false",health.state,health.cause,
        (unsigned long long)capture_epoch,(long long)health.open_age_ms,(unsigned long long)frames_published,
        (unsigned long long)supervisor.self_recoveries,width.load(),height.load(),received.load(),dropped.load(),superseded.load(),errors.load(),
        unsigned(length),(long long)health.frame_age_ms,last_error.load(),formats,trial,hd);
    // Defensive bounded fallback instead of exposing truncated JSON.
    if(n<0 || size_t(n)>=cap) snprintf(out,cap,"{}");
    xSemaphoreGive(mutex);
}
