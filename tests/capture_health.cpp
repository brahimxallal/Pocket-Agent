#include <cstdio>
#include <cstdlib>
static void check(bool okay,int line) {
    if(!okay) { fprintf(stderr,"Capture check failed at line %d\n",line); std::_Exit(1); }
}
#define CHECK(...) check(bool(__VA_ARGS__),__LINE__)
#ifdef WK_D7_POLICY_TEST
#include "d7_trial.cpp"
#include <cassert>
static unsigned transitions=0, health_ticks=0;
static bool configuring=false;
#if defined(WK_D7_PACKET_TRACE) && !WK_D7_PACKET_TRACE
static unsigned forwarded_calls=0;
static void fake_uvc_callback(usb_transfer_t*) { ++forwarded_calls; }
#endif
void video_reconfigure(bool value) {
    CHECK(value!=configuring); configuring=value; ++transitions;
}
void video_health_tick() { CHECK(!configuring); ++health_ticks; }
static usb_transfer_cb_t forwarded_callback=nullptr;
extern "C" esp_err_t __real_usb_host_transfer_submit(usb_transfer_t *t) {
    forwarded_callback=t->callback; return 0;
}
int main() {
    memcpy(fake_digest,stock_hash,32);
    memcpy(fake_ram+entry,original_entry,3);
    const uint8_t revision[]={0xd7,0x10,0x9a}; memcpy(fake_ram+0xf800,revision,3);
    memcpy(fake_ram+0xc60c+5*21,timing,21); memcpy(fake_ram+0xc60c,timing1080,21);
    for(const auto &field:fields) memcpy(fake_ram+field.addr,field.stock,field.n);
    std::atomic<unsigned> frames(3); std::atomic<bool> gone(false);
#if WK_TAILNET
    static bool saw_hd_active=false;
    fake_delay_hook=[]() {
        if(!d7_hd_active() || saw_hd_active) return;
        saw_hd_active=true;
        uint8_t payload[]={2,2,17,18};
        usb_transfer_t transfer; transfer.num_isoc_packets=1; transfer.bEndpointAddress=0x83;
        transfer.data_buffer=payload; transfer.data_buffer_size=sizeof(payload);
        transfer.isoc_packet_desc[0].actual_num_bytes=sizeof(payload);
        transfer.isoc_packet_desc[0].num_bytes=sizeof(payload);
        transfer.callback=fake_uvc_callback;
        CHECK(__wrap_usb_host_transfer_submit(&transfer)==0);
        transfer.callback(&transfer);
        CHECK(forwarded_calls==1 && packets==1 && payload_bytes==2 && eof_packets==1);
    };
#endif
    CHECK(d7_mode_pending());
    d7_test_stream(reinterpret_cast<void*>(1),frames,gone);
    CHECK(!d7_mode_pending() && !d7_hook_installed() && !configuring);
#if WK_TAILNET
    CHECK(saw_hd_active && !d7_hd_active());
    fake_delay_hook=nullptr;
#endif
#if defined(WK_D7_PACKET_TRACE) && !WK_D7_PACKET_TRACE
    CHECK(fake_trace_allocations==0);
    usb_transfer_t transfer; transfer.num_isoc_packets=1; transfer.bEndpointAddress=0x83;
    transfer.callback=fake_uvc_callback;
    const auto callback=transfer.callback;
    CHECK(__wrap_usb_host_transfer_submit(&transfer)==0);
    CHECK(transfer.callback!=callback && forwarded_callback==transfer.callback);
    transfer.callback(&transfer);
    CHECK(forwarded_calls==2 && transfer.callback==callback && packets==1); // Inactive trace forwards only.
#else
    CHECK(fake_trace_allocations==1); // Positive control for the trace-allocation detector.
#endif
    CHECK(transitions==4 && health_ticks>=100);
    CHECK(!memcmp(fake_ram+entry,original_entry,3));
    const unsigned calls=fake_usb_calls;
    d7_test_stream(reinterpret_cast<void*>(1),frames,gone);
    CHECK(fake_usb_calls==calls && transitions==4); // Finished startup is never replayed.
    CHECK(d7_request_mode(1920,10,2) && d7_mode_pending());
    d7_test_stream(reinterpret_cast<void*>(1),frames,gone);
    CHECK(!d7_mode_pending() && transitions==8); // Explicit same-mode request runs once.
    fake_feature_failure=true;
    CHECK(d7_request_mode(1280,10,2));
    d7_test_stream(reinterpret_cast<void*>(1),frames,gone);
    CHECK(!d7_mode_pending() && !configuring && transitions==10);
    const unsigned failed_calls=fake_usb_calls;
    d7_test_stream(reinterpret_cast<void*>(1),frames,gone);
    CHECK(fake_usb_calls==failed_calls); // Nor is a failed hook retried.
    selected_mps=UINT32_MAX; output_width=UINT32_MAX; output_height=UINT32_MAX;
    event_seen=UINT32_MAX; hd_count=UINT32_MAX;
#if !defined(WK_D7_PACKET_TRACE) || WK_D7_PACKET_TRACE
    packets=UINT32_MAX;
    payload_bytes=UINT32_MAX; eof_packets=UINT32_MAX; error_packets=UINT32_MAX;
#endif
    char status[640]; d7_status(status,sizeof(status));
    printf("{%s}\n",status+1);
    return 0;
}
#elif defined(WK_VIDEO_TEST) || defined(WK_HD_TAILNET_TEST)
#include "video.cpp"
#include <cassert>
#include <iostream>

const char *wireless_boot_id() { return "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"; }
int64_t wireless_input_at() { return 0; }
#ifdef WK_D7_HD_TRIAL
#ifdef WK_HD_TAILNET_TEST
static bool fake_d7_pending=true, fake_d7_hook=false, fake_d7_active=false;
static unsigned fake_d7_attempts=0;
bool d7_mode_pending() { return fake_d7_pending; }
bool d7_hook_installed() { return fake_d7_hook; }
bool d7_hd_active() { return fake_d7_active; }
bool d7_expected_frame(unsigned w,unsigned h) { return w==1920 && h==1080; }
void d7_test_stream(uvc_host_stream_hdl_t,const std::atomic<unsigned>&,const std::atomic<bool>&) {
    ++fake_d7_attempts; fake_d7_pending=false; fake_d7_hook=true; fake_d7_active=true;
}
#else
bool d7_mode_pending() { return false; }
bool d7_hook_installed() { return false; }
bool d7_expected_frame(unsigned,unsigned) { return true; }
void d7_test_stream(uvc_host_stream_hdl_t,const std::atomic<unsigned>&,const std::atomic<bool>&) {}
#endif
void d7_status(char *out,size_t n) {
    // Exercise the entire reserved trial allowance in the outer status formatter.
    snprintf(out,n,",\"d7\":{\"phase\":\"%0600d\"}",0);
}
#endif

int main() {
    mutex=xSemaphoreCreateMutex();
    latest=new uint8_t[LIMIT]; outgoing=new uint8_t[LIMIT];
    fake_now=1000000;
    camera_step();
    const uintptr_t old_token=callback_token.load();
    const uint64_t first_epoch=capture_epoch;
#ifdef WK_HD_TAILNET_TEST
    uint8_t jpeg[]={0xff,0xd8,0xff,0xc0,0,8,8,1,224,2,128,0,0xff,0xd9};
    uvc_host_frame_t frame; frame.vs_format.format=UVC_VS_FORMAT_MJPEG;
    frame.vs_format.h_res=640; frame.vs_format.v_res=480;
    frame.data=jpeg; frame.data_len=sizeof(jpeg);
    const auto publish=[&]() { on_frame(&frame,reinterpret_cast<void*>(callback_token.load())); };
    const auto unavailable=[&]() {
        char status[VIDEO_STATUS_CAPACITY]; video_status(status,sizeof(status));
        CHECK(strstr(status,"\"streaming\":false"));
        httpd_req_t snapshot, metadata;
        const auto before=fake_now;
        const bool immediate=!fake_d7_active || fake_d7_pending || !stream_open || disconnected || reconfiguring;
        video_snapshot(&snapshot); video_metadata(&metadata);
        if(immediate) CHECK(fake_now==before);
        CHECK(snapshot.status=="503 Service Unavailable" && snapshot.headers.empty());
        CHECK(metadata.status=="503 Service Unavailable");
    };
    publish(); publish(); publish();
    CHECK(history.count==3 && fake_d7_attempts==0); // Internal VGA warm-up must survive.
    unavailable();
    camera_step(); CHECK(fake_d7_attempts==1 && !fake_d7_pending);
    publish();
    char status[VIDEO_STATUS_CAPACITY]; video_status(status,sizeof(status));
    CHECK(strstr(status,"\"state\":\"fresh\"") && strstr(status,"\"hd_available\":false") &&
          strstr(status,"\"width\":640"));
    unavailable();
    // JPEG geometry, not the stale VGA USB descriptor, establishes HD.
    jpeg[7]=4; jpeg[8]=56; jpeg[9]=7; jpeg[10]=128; publish();
    CHECK(width==1920 && height==1080);
    httpd_req_t snapshot, metadata;
    video_snapshot(&snapshot); video_metadata(&metadata);
    CHECK(snapshot.status.empty() && snapshot.body.size()==sizeof(jpeg));
    CHECK(snapshot.headers.count("X-Capture-Epoch") && metadata.status.empty());
    // Tailnet sends one complete HTTP header, then the unchanged JPEG, through
    // the session send API. A partial/error send must never restart the response.
    CHECK(snapshot.send_calls==2);
    CHECK(snapshot.headers.size()==10);
    CHECK(snapshot.headers["Content-Type"]=="image/jpeg");
    CHECK(snapshot.headers["Content-Length"]==std::to_string(sizeof(jpeg)));
    CHECK(snapshot.headers["Cache-Control"]=="no-store");
    CHECK(snapshot.headers["X-Frame-Id"]==std::to_string(frame_id));
    CHECK(snapshot.headers["X-Capture-Epoch"]==std::to_string(capture_epoch));
    CHECK(snapshot.headers["X-Frame-Age-Ms"]=="0");
    CHECK(snapshot.headers["X-Boot-Id"]==wireless_boot_id());
    CHECK(snapshot.headers["X-Frame-Crc"]=="0000002a");
    CHECK(snapshot.headers["X-Frame-Stable"]==std::to_string(history.recent().stable));
    CHECK(snapshot.headers["X-Input-Age-Ms"]=="-1");
    CHECK(snapshot.body==std::string(reinterpret_cast<char*>(jpeg),sizeof(jpeg)));
    httpd_req_t partial; partial.send_limit=7;
    CHECK(video_snapshot(&partial)==ESP_OK && partial.wire==snapshot.wire);
    for(unsigned call: {1u,2u,3u}) {
        for(int failure: {0,-1,-2,-3}) {
            httpd_req_t broken; broken.send_limit=7; broken.fail_call=call; broken.send_error=failure;
            CHECK(video_snapshot(&broken)!=ESP_OK);
            CHECK(broken.send_calls==call && broken.wire==snapshot.wire.substr(0,7*(call-1)));
        }
    }
    httpd_req_t body_failed; body_failed.fail_call=2;
    CHECK(video_snapshot(&body_failed)!=ESP_OK && body_failed.send_calls==2);
    CHECK(body_failed.body.empty() && body_failed.wire==snapshot.wire.substr(0,snapshot.wire.size()-sizeof(jpeg)));
    // A second response has the same exact framing, so no bytes leak across a
    // persistent TLS session. Hardware acceptance also reuses the connection.
    httpd_req_t second; CHECK(video_snapshot(&second)==ESP_OK && second.wire==snapshot.wire);
    const uint64_t saved_id=frame_id, saved_epoch=capture_epoch.load();
    const auto saved_record=history.records[(history.next+7)%8];
    frame_id=UINT64_MAX; capture_epoch=UINT64_MAX;
    history.records[(history.next+7)%8].crc=UINT32_MAX;
    history.records[(history.next+7)%8].stable=UINT32_MAX;
    fake_now+=500000; // Largest permitted frame age, not a relaxed threshold.
    httpd_req_t maximum;
    CHECK(video_snapshot(&maximum)==ESP_OK && maximum.send_calls==2);
    CHECK(maximum.headers["X-Frame-Id"]=="18446744073709551615");
    CHECK(maximum.headers["X-Capture-Epoch"]=="18446744073709551615");
    CHECK(maximum.headers["X-Frame-Crc"]=="ffffffff");
    CHECK(maximum.headers["X-Frame-Stable"]=="4294967295");
    CHECK(maximum.headers["X-Frame-Age-Ms"]=="500");
    CHECK(maximum.body==snapshot.body);
    frame_id=saved_id; capture_epoch=saved_epoch;
    history.records[(history.next+7)%8]=saved_record; fake_now-=500000;
    // Bound each plaintext TLS write so typical tailnet TCP segments avoid a
    // small fourth packet for every 4096-byte record. Payload stays identical.
    const std::string large_body(11000,'x');
    httpd_req_t batched;
    CHECK(send_frame_bytes(&batched,large_body.data(),large_body.size())==ESP_OK);
    CHECK(batched.largest_send<=3600 && batched.send_calls==4 && batched.wire==large_body);
    httpd_req_t short_body; short_body.send_limit=1000;
    CHECK(send_frame_bytes(&short_body,large_body.data(),large_body.size())==ESP_OK);
    CHECK(short_body.largest_send<=3600 && short_body.send_calls==11 && short_body.wire==large_body);
    video_status(status,sizeof(status)); CHECK(strstr(status,"\"streaming\":true"));
    CHECK(strstr(status,"\"hd_available\":true"));
    fake_d7_active=false; publish(); unavailable(); // Failed restore can leave hook=true and HD geometry.
    fake_d7_active=true;
    fake_d7_pending=true; publish(); unavailable(); // Old HD is unusable once another mode is pending.
    fake_d7_pending=false; fake_d7_active=false; publish(); unavailable();
    fake_d7_active=true; publish(); fake_now+=500001; unavailable(); // Freshness is not relaxed.
    video_reconfigure(true); CHECK(capture_epoch>first_epoch && !length);
    httpd_req_t configuring_snapshot; video_snapshot(&configuring_snapshot);
    CHECK(configuring_snapshot.body=="Video stale, unavailable, or no new frame");
    httpd_req_t configuring_metadata; video_metadata(&configuring_metadata);
    CHECK(configuring_metadata.body=="Video stale or unavailable");
    publish(); CHECK(!length); video_reconfigure(false);
    jpeg[7]=1; jpeg[8]=224; jpeg[9]=2; jpeg[10]=128; publish(); unavailable();
    const uint64_t fallback_id=history.recent().id;
    jpeg[3]=0xda; publish(); CHECK(history.recent().id==fallback_id); jpeg[3]=0xc0;
    // A transient VGA frame is replaced by HD during the existing bounded wait.
    fake_delay_hook=[]() {
        fake_delay_hook=nullptr;
        static uint8_t hd[]={0xff,0xd8,0xff,0xc0,0,8,8,4,56,7,128,0,0xff,0xd9};
        uvc_host_frame_t next; next.vs_format.format=UVC_VS_FORMAT_MJPEG;
        next.data=hd; next.data_len=sizeof(hd);
        on_frame(&next,reinterpret_cast<void*>(callback_token.load()));
    };
    publish();
    const auto waiting_since=fake_now;
    httpd_req_t recovered; video_snapshot(&recovered);
    CHECK(recovered.status.empty() && recovered.headers.count("X-Capture-Epoch"));
    CHECK(fake_now>waiting_since && fake_now-waiting_since<=450000);
    strcpy(formats,"[\""); memset(formats+2,'x',sizeof(formats)-5); strcpy(formats+sizeof(formats)-3,"\"]");
    received=UINT32_MAX; dropped=UINT32_MAX; superseded=UINT32_MAX; errors=UINT32_MAX;
    video_status(status,sizeof(status));
    const std::string largest_status=status;
    uvc_host_stream_event_data_t gone; gone.type=UVC_HOST_DEVICE_DISCONNECTED;
    on_stream_event(&gone,reinterpret_cast<void*>(old_token)); unavailable();
    camera_step(); CHECK(capture_epoch>first_epoch && !history.count);
    on_frame(&frame,reinterpret_cast<void*>(old_token)); CHECK(!length);
    std::cout << "{\"hd_cases_passed\":true,\"status\":" << largest_status << "}\n";
    delete[] latest; delete[] outgoing;
    return 0;
#else
    const unsigned discovery_calls=fake_usb_calls;
    uvc_host_driver_event_data_t device={}; device.type=UVC_HOST_DRIVER_EVENT_DEVICE_CONNECTED;
    device.device_connected.dev_addr=1;
    on_device(&device,nullptr); CHECK(fake_usb_calls==discovery_calls);
    camera_step(); CHECK(fake_usb_calls==discovery_calls+1);
    uint8_t jpeg[]={0xff,0xd8,0xff,0xc0,0,8,8,0,180,1,64,0,0xff,0xd9};
    uvc_host_frame_t frame={}; frame.vs_format.format=UVC_VS_FORMAT_MJPEG;
    frame.vs_format.h_res=320; frame.vs_format.v_res=180;
    frame.data=jpeg; frame.data_len=sizeof(jpeg);
    on_frame(&frame,reinterpret_cast<void*>(old_token));
    CHECK(length==sizeof(jpeg) && frame_at==fake_now && history.recent().id==1);
    const auto stable=history.recent().stable;
    fake_now+=33000; on_frame(&frame,reinterpret_cast<void*>(old_token));
    CHECK(history.recent().stable==stable+1);
    char status[VIDEO_STATUS_CAPACITY]; video_status(status,sizeof(status));
    CHECK(strstr(status,"\"streaming\":true") && strstr(status,"\"state\":\"fresh\""));
    fake_now+=500001; video_status(status,sizeof(status));
    CHECK(strstr(status,"\"streaming\":false") && strstr(status,"\"state\":\"late\""));
    httpd_req_t req;
    video_snapshot(&req); CHECK(req.status=="503 Service Unavailable");
    fake_now=frame_at+5000000; camera_step(); video_status(status,sizeof(status));
    CHECK(strstr(status,"\"stall_cause\":\"no_callbacks\""));
    const unsigned usb_before=fake_usb_calls;
#ifdef WK_D7_HD_TRIAL
    jpeg[3]=0xda; on_frame(&frame,reinterpret_cast<void*>(old_token)); jpeg[3]=0xc0;
    CHECK(length==sizeof(jpeg) && history.recent().id==2); // Failed geometry is not publication.
#endif
    // Lock contention and malformed JPEGs are callbacks, not publication progress.
    fake_lock_available=false; on_frame(&frame,reinterpret_cast<void*>(old_token)); fake_lock_available=true;
    jpeg[0]=0; on_frame(&frame,reinterpret_cast<void*>(old_token)); jpeg[0]=0xff;
    video_status(status,sizeof(status));
    CHECK(strstr(status,"\"stall_cause\":\"invalid_frames\""));
    fake_now=frame_at+30000000; camera_step(); video_status(status,sizeof(status));
    CHECK(strstr(status,"\"state\":\"power_cycle_required\""));
    CHECK(fake_usb_calls==usb_before); // No reset, stop/start, close or reopen on stall.
    on_frame(&frame,reinterpret_cast<void*>(old_token)); camera_step();
    CHECK(supervisor.self_recoveries==1);
    video_reconfigure(true);
    CHECK(capture_epoch>first_epoch && !length && !frame_at && !history.count);
    on_frame(&frame,reinterpret_cast<void*>(old_token)); CHECK(!length);
    fake_now+=40000000; video_status(status,sizeof(status));
    CHECK(strstr(status,"\"state\":\"reconfiguring\""));
    video_reconfigure(false); video_status(status,sizeof(status));
    CHECK(strstr(status,"\"state\":\"waiting_first\"") && strstr(status,"\"frame_age_ms\":-1"));
    on_frame(&frame,reinterpret_cast<void*>(old_token));
    CHECK(history.recent().id==4 && history.recent().stable==1 && !history.interval_ms());
    httpd_req_t metadata; video_metadata(&metadata);
    CHECK(metadata.body.find("\"capture_epoch\":")!=std::string::npos);
    httpd_req_t snapshot; video_snapshot(&snapshot);
    CHECK(snapshot.headers.count("X-Capture-Epoch"));
    fake_now+=5000000; camera_step(); CHECK(supervisor.was_stalled);
    uvc_host_stream_event_data_t gone={}; gone.type=UVC_HOST_DEVICE_DISCONNECTED;
    on_stream_event(&gone,reinterpret_cast<void*>(old_token));
    on_frame(&frame,reinterpret_cast<void*>(old_token));
    camera_step();
    const uint64_t reconnect_epoch=capture_epoch;
    CHECK(reconnect_epoch>first_epoch && !length && !history.count);
    on_frame(&frame,reinterpret_cast<void*>(old_token));
    on_stream_event(&gone,reinterpret_cast<void*>(old_token));
    CHECK(!length && !disconnected); // An old event must not disconnect the new handle.
    on_frame(&frame,reinterpret_cast<void*>(callback_token.load()));
    CHECK(history.recent().id==5 && history.recent().stable==1);
    camera_step(); CHECK(supervisor.self_recoveries==1); // Replug is not self-recovery.
    const auto active_token=callback_token.load();
    fake_lock_hook=[]() { fake_lock_hook=nullptr; callback_token=callback_token.load()+1; };
    on_frame(&frame,reinterpret_cast<void*>(active_token));
    CHECK(history.recent().id==5); // Context is checked again after acquiring the mutex.
    callback_token=active_token;
    fake_lock_hook=[]() { fake_lock_hook=nullptr; ++capture_epoch; };
    on_frame(&frame,reinterpret_cast<void*>(active_token));
    CHECK(history.recent().id==5); // Same handle, but its publication epoch changed mid-callback.
    // Maximum legal formats string plus large counters must remain valid JSON.
    strcpy(formats,"[\""); memset(formats+2,'x',sizeof(formats)-5); strcpy(formats+sizeof(formats)-3,"\"]");
    received=UINT32_MAX; dropped=UINT32_MAX; superseded=UINT32_MAX; errors=UINT32_MAX;
    video_status(status,sizeof(status)); std::cout << status << '\n';
    char tiny[3]; video_status(tiny,sizeof(tiny)); CHECK(!strcmp(tiny,"{}"));
    // Failed start retains the handle: partially submitted transfers may exist.
    fake_start_result=1;
    on_stream_event(&gone,reinterpret_cast<void*>(callback_token.load())); camera_step();
    const unsigned failed_start_calls=fake_usb_calls;
    CHECK(stream && stream_open && last_error==1 && !length);
    camera_step(); CHECK(fake_usb_calls==failed_start_calls);
    fake_now=opened_at+30000000; camera_step(); video_status(status,sizeof(status));
    CHECK(strstr(status,"\"state\":\"power_cycle_required\""));
    CHECK(strstr(status,"\"stall_cause\":\"no_first_frame\""));
    delete[] latest; delete[] outgoing;
    return 0;
#endif
}
#else
#include "capture_health.h"
#include <cassert>
#include <cstring>

int main() {
    capture::Supervisor health;
    capture::Sample s;
    s.now_us=1000000;
    CHECK(!strcmp(health.tick(s).state,"no_device"));
    s.open=true; s.opened_at=s.now_us;
    CHECK(!strcmp(health.tick(s).state,"waiting_first"));
    s.now_us+=4999999;
    CHECK(!strcmp(health.tick(s).state,"waiting_first"));
    ++s.now_us;
    auto result=health.tick(s);
    CHECK(!strcmp(result.state,"stalled") && !strcmp(result.cause,"no_first_frame"));
    s.now_us=s.opened_at+30000000;
    CHECK(!strcmp(health.tick(s).state,"power_cycle_required"));
    s.published_at=s.now_us;
    CHECK(health.tick(s).fresh && health.self_recoveries==1);
    // Identical image content is deliberately absent from the classifier inputs.
    for(int i=0;i<100;++i) {
        s.now_us+=1000000; s.published_at=s.now_us;
        CHECK(health.tick(s).fresh && health.self_recoveries==1);
    }
    s.now_us=s.published_at+500000;
    CHECK(health.tick(s).fresh);
    ++s.now_us;
    CHECK(!strcmp(health.tick(s).state,"late"));
    s.now_us=s.published_at+4999999;
    CHECK(!strcmp(health.tick(s).state,"late"));
    ++s.now_us;
    result=health.tick(s);
    CHECK(!strcmp(result.state,"stalled") && !strcmp(result.cause,"no_callbacks"));
    s.callbacks_since_publication=7;
    CHECK(!strcmp(health.tick(s).cause,"invalid_frames"));
    s.now_us=s.published_at+30000000;
    CHECK(!strcmp(health.tick(s).state,"power_cycle_required"));
    s.published_at=s.now_us; s.callbacks_since_publication=0;
    CHECK(health.tick(s).fresh && health.self_recoveries==2);
    s.now_us=s.published_at-1;
    CHECK(health.tick(s).frame_age_ms==0);
    s.reconfiguring=true; s.now_us+=40000000;
    CHECK(!strcmp(health.tick(s).state,"reconfiguring"));
    s.reconfiguring=false; s.opened_at=s.now_us; s.published_at=0;
    CHECK(!strcmp(health.tick(s).state,"waiting_first"));
    s.gone_seen=true;
    CHECK(!strcmp(health.tick(s).state,"no_device"));
    s.gone_seen=false; s.opened_at=++s.now_us;
    CHECK(!strcmp(health.tick(s).state,"waiting_first"));
    return 0;
}
#endif
