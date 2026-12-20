#include "settings.h"
#include "station_dns.h"
#include "video.h"
#include "d7_trial.h"
#include "wireless_wire.h"
#include "sequence.h"
#include "netsetup.h"
#if WK_TAILNET
#include "tailnet.h"
#endif
#include "esp_heap_caps.h"
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "cJSON.h"
#include "driver/gpio.h"
#include "driver/uart.h"
#include "esp_event.h"
#include "esp_https_server.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_ota_ops.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "lwip/sockets.h"
#include "mbedtls/ssl.h"

static std::atomic<bool> online(false), killed(false), update_mode(false);
static std::atomic<uint32_t> link_epoch(0);
static SemaphoreHandle_t control_mutex;
static uint32_t uart_session, uart_seq=0, network_seq=0, session_epoch=0;
static char boot_id[33], session[33]="";
static bool control_ok=false, last_ok=false;
#if WK_TAILNET
// Owner binding of the current session and the running sequence (tailnet_guard.h).
static uint32_t session_binding=0; static bool session_cleaned=false; // Guarded by control_mutex.
static std::atomic<uint32_t> player_binding(0);
static std::atomic<bool> lease_lost(false);
static bool binding_lost(uint32_t binding) { return tailnet_lost(binding); }
#else
static constexpr uint32_t session_binding=0;
static bool binding_lost(uint32_t) { return false; }
#endif
static wireless::Packet last_command={}; // HTTP identity, never replayed on UART.
static std::atomic<unsigned> uart_failures(0), commands(0);
static std::atomic<unsigned> last_uart_status(255);
static std::atomic<int64_t> last_uart_us(0);
static wireless::Parser parser;
static wireless::AbsoluteCapability absolute_capability; // Guarded by control_mutex.
static sequence::BaudPolicy baud_policy(WK_UART_FAST_BAUD);
static sequence::Player player; // Guarded by control_mutex, including retained results.
static uint8_t *sequence_body;
static bool held_input=false, player_initially_held=false;
static std::atomic<bool> sequence_cancel(false);
static std::atomic<uint32_t> player_epoch(0), player_generation(0), uart_baud(38400);
static std::atomic<int64_t> acknowledged_input_us(0), sequence_lease_us(0);
static SemaphoreHandle_t player_ready;
static TaskHandle_t player_waiter=nullptr, uart_waiter=nullptr;
static esp_timer_handle_t player_timer, uart_timer;
int64_t wireless_input_at() { return acknowledged_input_us.load(); }
static int64_t input_age_ms() {
    const int64_t at=wireless_input_at(); return wireless::input_age_ms(esp_timer_get_time(),at);
}
static void notify_waiter(void *arg) { xTaskNotifyGive(*static_cast<TaskHandle_t*>(arg)); }
static void stop_timer(esp_timer_handle_t timer) {
    const esp_err_t err=esp_timer_stop(timer);
    if(err!=ESP_OK && err!=ESP_ERR_INVALID_STATE) ESP_ERROR_CHECK(err);
}
static void timer_sleep(esp_timer_handle_t timer,TaskHandle_t &waiter,uint32_t us) {
    if(!us) return;
    waiter=xTaskGetCurrentTaskHandle();
    const int64_t deadline=esp_timer_get_time()+int64_t(us);
    for(;;) {
        const int64_t remaining=deadline-esp_timer_get_time();
        if(remaining<=0) break;
        stop_timer(timer);
        ulTaskNotifyTake(pdTRUE,0);
        ESP_ERROR_CHECK(esp_timer_start_once(timer,uint64_t(remaining)));
        ulTaskNotifyTake(pdTRUE,portMAX_DELAY);
        stop_timer(timer);
    }
    ulTaskNotifyTake(pdTRUE,0);
}
const char *wireless_boot_id() { return boot_id; }

static void random_hex(char *out) {
    uint8_t bytes[16]; esp_fill_random(bytes,sizeof(bytes));
    for(unsigned i=0;i<16;i++) snprintf(out+i*2,3,"%02x",bytes[i]);
}
static bool control_failure(bool count=true) {
    control_ok=false; absolute_capability.invalidate(wireless::UART_USB_UNCONFIRMED);
    if(count) ++uart_failures;
    return false;
}
static bool uart_command(uint8_t op,const uint8_t *data=nullptr,bool negotiate=false,bool probe=false,bool count_failure=true) {
    last_uart_status=255;
    if(uart_seq==UINT32_MAX) return control_failure(count_failure);
    const uint32_t epoch=link_epoch;
    wireless::Packet packet={}; packet.op=op; packet.session=uart_session; packet.seq=++uart_seq;
    if(data) memcpy(packet.data,data,12);
    uart_flush_input(UART_NUM_1); parser.n=0;
    const int64_t start=esp_timer_get_time();
    sequence::UartExchange exchange(packet,start,probe?40000:250000,probe?0:60000);
    if(uart_write_bytes(UART_NUM_1,exchange.bytes,sizeof(exchange.bytes))!=sizeof(exchange.bytes)) return control_failure(count_failure);
    for(;;) {
        const sequence::ExchangeAction action=exchange.poll(esp_timer_get_time());
        if(action==sequence::EXPIRED) break;
        if(action==sequence::RETRY) {
            // Called under control_mutex: a lost tailnet session never retries input.
            if(!sequence::input_retry_allowed(op,killed,gpio_get_level(GPIO_NUM_0)==0,
                    epoch,link_epoch,online,update_mode,sequence_cancel || binding_lost(session_binding))) break;
            if(uart_write_bytes(UART_NUM_1,exchange.bytes,sizeof(exchange.bytes))!=sizeof(exchange.bytes)) break;
        }
        const uint32_t left=exchange.remaining(esp_timer_get_time());
        if(!left) continue;
        // Floor to whole ticks: a blocking read never exceeds the remaining budget.
        const TickType_t ticks=TickType_t(uint64_t(left)*configTICK_RATE_HZ/1000000);
        uint8_t bytes[wireless::SIZE];
        const int n=uart_read_bytes(UART_NUM_1,bytes,sizeof(bytes),ticks);
        for(int i=0;i<n;++i) {
            wireless::Packet ack={}; const int64_t now=esp_timer_get_time();
            if(!parser.feed(bytes[i],uint32_t(now/1000),ack) || !exchange.receive(ack,now)) continue;
            last_uart_us=now-start; last_uart_status=ack.data[0];
            if(ack.data[0]!=wireless::OK) return control_failure(); // A matched error is a real failure.
            if(op==wireless::REPORT || op==wireless::ABSOLUTE) acknowledged_input_us=now;
            if(op==wireless::REPORT) held_input=sequence::holds_input(packet.data);
            if(op==wireless::OPEN || op==wireless::RELEASE) held_input=false;
            if(negotiate) absolute_capability.observe_open(packet,ack,epoch);
            return true;
        }
        if(n<=0 && !ticks) {
            const uint32_t rest=exchange.remaining(esp_timer_get_time());
            if(rest) timer_sleep(uart_timer,uart_waiter,rest);
        }
    }
    last_uart_us=esp_timer_get_time()-start;
    return control_failure(count_failure); // Only the one identical, deduplicated retransmission is allowed.
}
// Called under control_mutex. Wi-Fi epochs never change a physical UART baud.
static bool baud_command(void *,uint8_t op,uint32_t baud,bool probe,bool count_failure) {
    ESP_ERROR_CHECK(uart_set_baudrate(UART_NUM_1,baud)); uart_baud=baud;
    return uart_command(op,nullptr,op==wireless::OPEN,probe,count_failure);
}
static uint8_t baud_status(void *) { return uint8_t(last_uart_status.load()); }
static const sequence::BaudHooks baud_hooks={nullptr,baud_command,baud_status};
static bool open_uart_session(bool reconnect=false) { return baud_policy.open(baud_hooks,reconnect); }
static bool release_uart() { return baud_policy.release(baud_hooks); }
// Called under control_mutex; status can revoke evidence, never establish it.
static bool control_active() {
    const bool active=control_ok && !binding_lost(session_binding) && session_epoch==link_epoch && online && !killed && !update_mode;
    if(!active) {
        control_ok=false;
        if(absolute_capability.reason!=wireless::UART_USB_UNCONFIRMED)
            absolute_capability.invalidate(wireless::RECONNECT_REQUIRED);
    }
    return active;
}
// Delay-side gate uses atomics only: no video/control mutex inversion.
static const char *sequence_stop(void *generation) {
    if(generation && *static_cast<uint32_t*>(generation)!=player_generation) return "cancelled";
    if(sequence_cancel) return "cancelled";
#if WK_TAILNET
    if(binding_lost(player_binding)) return "tailnet";
#endif
    if(killed || gpio_get_level(GPIO_NUM_0)==0) return "kill_switch";
    if(update_mode) return "update_mode";
    if(!online || player_epoch!=link_epoch) return "link_epoch";
    if(sequence::lease_expired(esp_timer_get_time(),sequence_lease_us)) return "lease";
    return "";
}
static uint8_t sequence_send(void *,uint8_t op,const uint8_t *report) {
    ++commands;
    return uart_command(op,report) ? uint8_t(wireless::OK) : uint8_t(last_uart_status.load());
}
static int64_t sequence_now(void *) { return esp_timer_get_time(); }
static void sequence_sleep(void *,uint32_t us) { timer_sleep(player_timer,player_waiter,us); }
static bool sequence_release(void *) { return uart_command(wireless::RELEASE); }
static const sequence::Hooks player_hooks={nullptr,sequence_send,sequence_now,sequence_sleep,sequence_stop,sequence_release};
static void cancel_sequence_locked(const char *reason) {
    sequence_cancel=true; ++player_generation;
    player.abort(player_hooks,"cancelled",reason);
}
// A silent controller can lose the data path while coordinator authority stays
// fresh. Revoke input immediately under control_mutex; the safety task owns the
// epoch advance so its delayed cleanup cannot stop a replacement connection.
static void lease_abort_locked() {
#if WK_TAILNET
    if(tailnet::lease_revokes(session_binding,session_cleaned)) {
        control_ok=false;
        if(absolute_capability.reason!=wireless::UART_USB_UNCONFIRMED)
            absolute_capability.invalidate(wireless::RECONNECT_REQUIRED);
        lease_lost=true;
    }
#endif
    player.abort(player_hooks,"cancelled","lease");
}
static void player_task(void *) {
    for(;;) {
        xSemaphoreTake(player_ready,portMAX_DELAY);
        for(;;) {
            xSemaphoreTake(control_mutex,portMAX_DELAY);
            if(player.running() && !control_active()) cancel_sequence_locked("inactive");
#if WK_TAILNET
            const bool was_running=player.running();
#endif
            player.tick(player_hooks);
#if WK_TAILNET
            if(was_running && !player.running() && !strcmp(player.result.reason,"lease")) lease_abort_locked();
#endif
            const bool running=player.running(); const int64_t wake=player.wake_us;
            uint32_t generation=player_generation;
            xSemaphoreGive(control_mutex);
            if(!running) break;
            sequence::Hooks waiting=player_hooks; waiting.context=&generation;
            sequence::wait_until(waiting,wake);
        }
    }
}
static void absolute_status(char *out,size_t size,bool active) {
    const uint32_t epoch=link_epoch;
    snprintf(out,size,"{\"revision\":1,\"capture\":true,\"promicro\":%s,\"ready\":%s,\"reason\":\"%s\"}",
        absolute_capability.promicro?"true":"false",
        absolute_capability.ready(uart_session,epoch,active)?"true":"false",
        wireless::absolute_reason(absolute_capability.reason_for(uart_session,epoch,active)));
}
static bool authenticate(httpd_req_t *req,uint32_t *binding=nullptr) {
#if WK_TAILNET
    // Tunnel requests need live tailnet authority first; bearer/session stay independent.
    uint32_t admitted=0;
    if(!tailnet_admit(httpd_req_to_sockfd(req),admitted)) return false;
    if(binding) *binding=admitted;
#else
    (void)binding;
#endif
    // A verified TLS server certificate protects the token and JPEGs on the LAN.
    char actual[80]={}, expected[80]; snprintf(expected,sizeof(expected),"Bearer %s",WK_TOKEN);
    if(httpd_req_get_hdr_value_str(req,"Authorization",actual,sizeof(actual))!=ESP_OK) return false;
    unsigned difference=0;
    for(unsigned i=0;i<sizeof(actual);i++) difference|=uint8_t(actual[i])^uint8_t(i<strlen(expected)?expected[i]:0);
    if(difference || strlen(WK_TOKEN)!=64) return false;
    const int no_delay=1;
    if(setsockopt(httpd_req_to_sockfd(req),IPPROTO_TCP,TCP_NODELAY,&no_delay,sizeof(no_delay))!=0)
        ESP_LOGW("wireless","Socket could not enable TCP_NODELAY");
    return true;
}
static esp_err_t error(httpd_req_t *req,const char *status,const char *message) {
    httpd_resp_set_status(req,status); httpd_resp_set_type(req,"text/plain");
    return httpd_resp_sendstr(req,message);
}
static esp_err_t json_reply(httpd_req_t *req,const char *text) {
    httpd_resp_set_type(req,"application/json"); return httpd_resp_sendstr(req,text);
}
static bool read_body(httpd_req_t *req,char *body,size_t capacity) {
    if(req->content_len<=0 || size_t(req->content_len)>=capacity) return false;
    size_t received=0;
    while(received<size_t(req->content_len)) {
        int n=httpd_req_recv(req,body+received,req->content_len-received);
        if(n<=0) return false;
        received+=size_t(n);
    }
    body[received]=0; return true;
}
static esp_err_t connect_handler(httpd_req_t *req) {
    uint32_t binding=0;
    if(!authenticate(req,&binding)) return error(req,"401 Unauthorized","Unauthorized");
    char body[8]; if(!read_body(req,body,sizeof(body)) || strcmp(body,"{}")) return error(req,"400 Bad Request","Expected empty object");
    xSemaphoreTake(control_mutex,portMAX_DELAY);
    cancel_sequence_locked("connect");
    control_ok=false; absolute_capability.reset();
    const uint32_t epoch=link_epoch;
    const bool ready=online && !killed && !update_mode && open_uart_session(true);
    if(!ready || epoch!=link_epoch || !online || killed || update_mode || binding_lost(binding)) {
        control_active();
        xSemaphoreGive(control_mutex); return error(req,"503 Service Unavailable","Pro Micro USB/UART not ready or control stopped");
    }
#if WK_TAILNET
    session_binding=binding; session_cleaned=false; // replaces any previous owner
#endif
    random_hex(session); network_seq=0; last_command={}; session_epoch=epoch; control_ok=true; player.forget(); sequence_cancel=false;
    char capability[160], reply[512]; absolute_status(capability,sizeof(capability),true);
    snprintf(reply,sizeof(reply),"{\"session\":\"%s\",\"watchdog_ms\":1500,\"boot_id\":\"%s\",\"absolute_pointer\":%s,\"api\":3,\"features\":{\"sequence\":1,\"frame_meta\":1,\"uart_retry\":1,\"capture_health\":1},\"uart_baud\":%lu}",session,boot_id,capability,(unsigned long)uart_baud.load());
    xSemaphoreGive(control_mutex); return json_reply(req,reply);
}
static int hex_digit(char c) { return c>='0' && c<='9'?c-'0':c>='a' && c<='f'?c-'a'+10:-1; }
static esp_err_t release_handler(httpd_req_t *req) {
    uint32_t binding=0;
    if(!authenticate(req,&binding)) return error(req,"401 Unauthorized","Unauthorized");
    char body[8]; if(!read_body(req,body,sizeof(body)) || strcmp(body,"{}")) return error(req,"400 Bad Request","Expected empty object");
#if WK_TAILNET
    // Check session route ownership before publishing sequence_cancel so a
    // cross-route or stale-epoch release cannot cancel an active session.
    xSemaphoreTake(control_mutex,portMAX_DELAY);
    if((control_ok || player.running()) &&
       (!tailnet::same_route(session_binding,binding) ||
        (!binding_lost(session_binding) && binding!=session_binding))) {
        xSemaphoreGive(control_mutex);
        return error(req,"409 Conflict","Session invalid; reconnect explicitly");
    }
#else
    sequence_cancel=true; // Publish the stop before waiting for an in-flight UART exchange.
    xSemaphoreTake(control_mutex,portMAX_DELAY);
#endif
    const bool running=player.running(); cancel_sequence_locked("release");
    const bool ok=running ? player.result.released==1 : release_uart();
    xSemaphoreGive(control_mutex);
    return json_reply(req,ok?"{\"ok\":true}":"{\"ok\":false}");
}
static esp_err_t command_handler(httpd_req_t *req) {
    uint32_t binding=0;
    if(!authenticate(req,&binding)) return error(req,"401 Unauthorized","Unauthorized");
    char body[256]; if(!read_body(req,body,sizeof(body))) return error(req,"400 Bad Request","Bounded command required");
    // cJSON exposes NUL-terminated strings: reject hidden suffixes before parsing.
    if(strlen(body)!=size_t(req->content_len) || strstr(body,"\\u0000"))
        return error(req,"400 Bad Request","Invalid command string");
    const char *end=nullptr;
    cJSON *root=cJSON_ParseWithOpts(body,&end,true);
    if(!root) return error(req,"400 Bad Request","Malformed JSON");
    cJSON *s=cJSON_GetObjectItemCaseSensitive(root,"session"), *q=cJSON_GetObjectItemCaseSensitive(root,"seq"), *r=cJSON_GetObjectItemCaseSensitive(root,"report");
    cJSON *tag=cJSON_GetObjectItemCaseSensitive(root,"op");
    const uint8_t op=tag ? wireless::ABSOLUTE : wireless::REPORT;
    bool valid=cJSON_IsObject(root) && cJSON_GetArraySize(root)==(tag?4:3) &&
        (!tag || (cJSON_IsString(tag) && !strcmp(tag->valuestring,"absolute"))) &&
        cJSON_IsString(s) && strlen(s->valuestring)==32 &&
        cJSON_IsNumber(q) && q->valuedouble>=1 && q->valuedouble<=UINT32_MAX && std::floor(q->valuedouble)==q->valuedouble &&
        cJSON_IsString(r) && strlen(r->valuestring)==24;
    uint8_t report[12]={};
    if(valid) for(unsigned i=0;i<12;i++) {
        int a=hex_digit(r->valuestring[2*i]), b=hex_digit(r->valuestring[2*i+1]);
        if(a<0 || b<0) { valid=false; break; } report[i]=uint8_t(a*16+b);
    }
    if(!valid || !(op==wireless::ABSOLUTE ? wireless::valid_absolute(report,sizeof(report)) : wireless::valid_report(report))) {
        cJSON_Delete(root); return error(req,"400 Bad Request","Invalid report");
    }
    xSemaphoreTake(control_mutex,portMAX_DELAY);
    if(player.running()) {
        xSemaphoreGive(control_mutex); cJSON_Delete(root); return error(req,"409 Conflict","busy");
    }
    const uint32_t seq=uint32_t(q->valuedouble);
    const bool active=control_active();
    if(strcmp(s->valuestring,session)
#if WK_TAILNET
       || !tailnet::same_route(session_binding,binding)
#endif
    ) {
        xSemaphoreGive(control_mutex); cJSON_Delete(root); return error(req,"409 Conflict","Session invalid; reconnect explicitly");
    }
    wireless::Packet command={}; command.op=op; command.session=uart_session; command.seq=seq;
    memcpy(command.data,report,sizeof(report));
    if(seq==network_seq && wireless::same_command(command,last_command)) {
        // Return retained outcome; this path never emits UART input.
        // Failed delivery also remains retrievable after readiness is revoked.
    } else if(!active
#if WK_TAILNET
              || binding!=session_binding
#endif
    ) {
        xSemaphoreGive(control_mutex); cJSON_Delete(root); return error(req,"409 Conflict","Session invalid; reconnect explicitly");
    } else if(seq==network_seq+1 && network_seq!=UINT32_MAX) {
        if(op==wireless::ABSOLUTE && !absolute_capability.ready(uart_session,link_epoch,active)) {
            const char *reason=wireless::absolute_reason(absolute_capability.reason_for(uart_session,link_epoch,active));
            xSemaphoreGive(control_mutex); cJSON_Delete(root); return error(req,"409 Conflict",reason);
        }
        player.forget(); network_seq=seq; last_command=command; ++commands; sequence_cancel=false;
        last_ok=uart_command(op,report);
        if(!control_active()) last_ok=false;
    } else {
        xSemaphoreGive(control_mutex); cJSON_Delete(root); return error(req,"409 Conflict","Old, skipped or colliding sequence");
    }
    char reply[128]; snprintf(reply,sizeof(reply),"{\"ok\":%s,\"seq\":%lu%s}",last_ok?"true":"false",(unsigned long)seq,
        op==wireless::ABSOLUTE?",\"op\":\"absolute\"":"");
    xSemaphoreGive(control_mutex); cJSON_Delete(root); return json_reply(req,reply);
}
static bool sequence_query(httpd_req_t *req,uint32_t &seq,unsigned &wait_ms,bool require_seq) {
    char query[128]={}, value[32]={}; seq=0; wait_ms=0;
    if(httpd_req_get_url_query_len(req)) {
        if(httpd_req_get_url_query_str(req,query,sizeof(query))!=ESP_OK) return false;
        const esp_err_t wait= httpd_query_key_value(query,"wait_ms",value,sizeof(value));
        if(wait==ESP_OK) {
            char *end=nullptr; const long n=strtol(value,&end,10);
            if(!*value || *end) return false;
            wait_ms=n<0 ? 0 : n>250 ? 250 : unsigned(n);
        } else if(wait!=ESP_ERR_NOT_FOUND) return false;
        if(require_seq) {
            if(httpd_query_key_value(query,"seq",value,sizeof(value))!=ESP_OK || value[0]<'0' || value[0]>'9') return false;
            char *end=nullptr; const unsigned long long n=strtoull(value,&end,10);
            if(*end || !n || n>UINT32_MAX) return false;
            seq=uint32_t(n);
        }
    }
    return !require_seq || seq;
}
static esp_err_t sequence_reply(httpd_req_t *req,uint32_t seq,unsigned wait_ms) {
    const int64_t deadline=esp_timer_get_time()+int64_t(wait_ms)*1000;
    sequence::Result result; uint32_t checksum=0;
    for(;;) {
        xSemaphoreTake(control_mutex,portMAX_DELAY);
        if(!player.present || player.result.seq!=seq) {
            xSemaphoreGive(control_mutex); return error(req,"404 Not Found","Unknown sequence");
        }
        result=player.result; checksum=player.crc; const bool running=player.running();
        if(running) result.elapsed_ms=(esp_timer_get_time()-player.started_us)/1000;
        xSemaphoreGive(control_mutex);
        if(!running || deadline-esp_timer_get_time()<1000000/configTICK_RATE_HZ) break;
        vTaskDelay(1);
    }
    char out[448];
    snprintf(out,sizeof(out),"{\"seq\":%lu,\"crc\":\"%08lx\",\"state\":\"%s\",\"completed\":%u,\"count\":%u,"
        "\"released\":%s,\"uart_status\":%u,\"reason\":\"%s\",\"elapsed_ms\":%lld,\"frame_id\":%llu,\"input_age_ms\":%lld}",
        (unsigned long)result.seq,(unsigned long)checksum,result.state,result.completed,result.count,
        result.released<0 ? "null" : result.released ? "true" : "false",result.uart_status,result.reason,
        (long long)result.elapsed_ms,(unsigned long long)video_frame_id(),(long long)input_age_ms());
    return json_reply(req,out);
}
static esp_err_t sequence_get_handler(httpd_req_t *req) {
    uint32_t binding=0;
    if(!authenticate(req,&binding)) return error(req,"401 Unauthorized","Unauthorized");
    uint32_t seq; unsigned wait;
    if(!sequence_query(req,seq,wait,true)) return error(req,"400 Bad Request","Invalid sequence query");
    xSemaphoreTake(control_mutex,portMAX_DELAY);
#if WK_TAILNET
    if(!tailnet::same_route(session_binding,binding)) {
        xSemaphoreGive(control_mutex);
        return error(req,"409 Conflict","Session invalid; reconnect explicitly");
    }
#endif
    if(player.present && player.result.seq==seq && player.running()) {
        const int64_t now=esp_timer_get_time();
        if(sequence::lease_expired(now,sequence_lease_us)) lease_abort_locked();
#if WK_TAILNET
        else if(binding==session_binding) sequence_lease_us=now;
#else
        else sequence_lease_us=now;
#endif
    }
    xSemaphoreGive(control_mutex);
    return sequence_reply(req,seq,wait);
}
static esp_err_t sequence_post_handler(httpd_req_t *req) {
    uint32_t binding=0;
    if(!authenticate(req,&binding)) return error(req,"401 Unauthorized","Unauthorized");
    uint32_t unused; unsigned wait;
    if(!sequence_query(req,unused,wait,false)) return error(req,"400 Bad Request","Invalid sequence query");
    if(!sequence::valid_length(size_t(req->content_len))) return error(req,"400 Bad Request","bad_length");
    char type[48]={};
    if(httpd_req_get_hdr_value_str(req,"Content-Type",type,sizeof(type))!=ESP_OK || strcmp(type,"application/octet-stream"))
        return error(req,"400 Bad Request","Expected application/octet-stream");
    xSemaphoreTake(control_mutex,portMAX_DELAY);
    const bool copying=!player.running()
#if WK_TAILNET
        && tailnet::same_route(session_binding,binding)
#endif
        ;
    xSemaphoreGive(control_mutex);
    sequence::Validator validator(size_t(req->content_len),false);
    uint8_t chunk[256]; size_t received=0;
    while(received<size_t(req->content_len)) {
        const size_t left=size_t(req->content_len)-received;
        const int n=httpd_req_recv(req,(char*)chunk,left<sizeof(chunk)?left:sizeof(chunk));
        if(n<=0) return error(req,"400 Bad Request","bad_length");
        validator.feed(chunk,size_t(n));
        if(copying) memcpy(sequence_body+received,chunk,size_t(n));
        received+=size_t(n);
    }
    xSemaphoreTake(control_mutex,portMAX_DELAY);
    if(player.running() && sequence::lease_expired(esp_timer_get_time(),sequence_lease_us))
        lease_abort_locked();
    const uint32_t seq=wireless::get(validator.header+20);
    const char *decision=player.inspect(seq,received,wireless::get(validator.trailer),network_seq);
    const bool duplicate=!strcmp(decision,"duplicate");
    const char *code=validator.code(duplicate ? player_initially_held : held_input);
    if(strcmp(code,"ok")) {
        xSemaphoreGive(control_mutex); return error(req,"400 Bad Request",code);
    }
    bool same_session=strlen(session)==32;
    for(unsigned i=0;i<16 && same_session;++i)
        same_session=validator.header[4+i]==uint8_t(hex_digit(session[i*2])*16+hex_digit(session[i*2+1]));
#if WK_TAILNET
    same_session=same_session && tailnet::same_route(session_binding,binding) &&
        (duplicate || binding==session_binding);
#endif
    // Retained identity is read-only and remains available after control failure.
    const bool active=!duplicate && same_session && control_active();
    const sequence::PostAccess access=sequence::post_access(same_session,duplicate,active,
        duplicate || !validator.absolute || absolute_capability.ready(uart_session,link_epoch,active));
    if(access==sequence::SESSION_CONFLICT || access==sequence::INACTIVE) {
        xSemaphoreGive(control_mutex); return error(req,"409 Conflict","Session invalid; reconnect explicitly");
    }
    if(access==sequence::RETAINED) {
        if(player.running()
#if WK_TAILNET
           && binding==session_binding
#endif
        ) sequence_lease_us=esp_timer_get_time();
        xSemaphoreGive(control_mutex); return sequence_reply(req,seq,wait);
    }
    if(access==sequence::UNSUPPORTED) {
        const char *reason=wireless::absolute_reason(absolute_capability.reason_for(uart_session,link_epoch,active));
        xSemaphoreGive(control_mutex); return error(req,"409 Conflict",reason);
    }
    if(!duplicate) {
        if(!copying || !strcmp(decision,"busy")) {
            xSemaphoreGive(control_mutex); return error(req,"409 Conflict","busy");
        }
        if(strcmp(decision,"accepted")) {
            xSemaphoreGive(control_mutex); return error(req,"409 Conflict","Old, skipped or colliding sequence");
        }
        player_initially_held=held_input; player_epoch=session_epoch; ++player_generation; sequence_cancel=false;
#if WK_TAILNET
        player_binding=session_binding;
#endif
        sequence_lease_us=esp_timer_get_time();
        player.accept(sequence_body,received,network_seq,sequence_lease_us);
        network_seq=seq; last_command={}; xSemaphoreGive(player_ready);
    }
    xSemaphoreGive(control_mutex);
    return sequence_reply(req,seq,wait);
}
static esp_err_t status_handler(httpd_req_t *req) {
    if(!authenticate(req)) return error(req,"401 Unauthorized","Unauthorized");
    static char video[VIDEO_STATUS_CAPACITY], out[VIDEO_STATUS_CAPACITY+2048]; // HTTPS shares one task.
    char capability[160], net[128]=""; video_status(video,sizeof(video));
#if WK_SETUP_AP
    char network[96]; netsetup_status(network,sizeof(network));
    snprintf(net,sizeof(net),",\"net\":%s",network);
#endif
#if WK_TAILNET
    char tunnel[352], remote[512]; tailnet_status(tunnel,sizeof(tunnel));
    snprintf(remote,sizeof(remote),",\"tailnet\":%s,\"heap_internal_free\":%lu,\"heap_internal_min\":%lu",tunnel,
        (unsigned long)heap_caps_get_free_size(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT),
        (unsigned long)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL|MALLOC_CAP_8BIT));
#else
    const char *remote="";
#endif
    wifi_ap_record_t ap={};
    const int rssi=esp_wifi_sta_get_ap_info(&ap)==ESP_OK?ap.rssi:0;
    xSemaphoreTake(control_mutex,portMAX_DELAY);
    const bool active=control_active();
    absolute_status(capability,sizeof(capability),active);
    xSemaphoreGive(control_mutex);
    snprintf(out,sizeof(out),"{\"boot_id\":\"%s\",\"control_connected\":%s,\"killed\":%s,"
        "\"mouse\":\"relative\",\"absolute_pointer\":%s,\"api\":3,\"features\":{\"sequence\":1,\"frame_meta\":1,\"uart_retry\":1,\"capture_health\":1},\"uart_baud\":%lu,\"input_age_ms\":%lld,\"tx_gpio\":%d,\"rx_gpio\":%d,"
        "\"commands\":%u,\"uart_failures\":%u,\"last_uart_us\":%lld,\"uart_last_status\":%u,\"wifi_rssi_dbm\":%d,\"cpu_mhz\":%d,\"heap_free\":%lu,\"uptime_ms\":%lld,\"video\":%s%s%s}",
        boot_id,active?"true":"false",killed?"true":"false",capability,(unsigned long)uart_baud.load(),(long long)input_age_ms(),WK_UART_TX_GPIO,WK_UART_RX_GPIO,commands.load(),uart_failures.load(),
        (long long)last_uart_us.load(),last_uart_status.load(),rssi,CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ,
        (unsigned long)esp_get_free_heap_size(),(long long)(esp_timer_get_time()/1000),video,net,remote);
    return json_reply(req,out);
}
static esp_err_t frame_handler(httpd_req_t *req) {
    if(!authenticate(req)) return error(req,"401 Unauthorized","Unauthorized");
    httpd_resp_set_hdr(req,"Cache-Control","no-store"); return video_snapshot(req);
}
static esp_err_t frames_handler(httpd_req_t *req) {
    if(!authenticate(req)) return error(req,"401 Unauthorized","Unauthorized");
    httpd_resp_set_hdr(req,"Cache-Control","no-store"); return video_metadata(req);
}
static void reboot_task(void *) { vTaskDelay(pdMS_TO_TICKS(1000)); esp_restart(); }
#ifdef WK_D7_HD_TRIAL
#if WK_D7_PACKET_TRACE
static esp_err_t d7_trace_handler(httpd_req_t *req) {
#if WK_TAILNET
    if(!tailnet_maintenance_allowed(httpd_req_to_sockfd(req)))
        return error(req,"403 Forbidden","Capture diagnostics are local-only");
#endif
    if (!authenticate(req)) return error(req,"401 Unauthorized","Unauthorized");
    return d7_trace_snapshot(req);
}
#endif
static esp_err_t d7_mode_handler(httpd_req_t *req) {
#if WK_TAILNET
    if(!tailnet_maintenance_allowed(httpd_req_to_sockfd(req)))
        return error(req,"403 Forbidden","Capture mode changes are local-only");
#endif
    if (!authenticate(req)) return error(req,"401 Unauthorized","Unauthorized");
    char q[64]={}, suffix; unsigned w=0,usb=0,raster=0;
    if (req->content_len || httpd_req_get_url_query_str(req,q,sizeof(q))!=ESP_OK ||
        sscanf(q,"width=%u&fps=%u&raster=%u%c",&w,&usb,&raster,&suffix)!=3 ||
        !d7_request_mode(w,usb,raster)) return error(req,"400 Bad Request","Invalid capture mode");
    return json_reply(req,"{\"queued\":true}");
}
#endif
static esp_err_t ota_handler(httpd_req_t *req) {
#if WK_TAILNET
    if(!tailnet_maintenance_allowed(httpd_req_to_sockfd(req)))
        return error(req,"403 Forbidden","Firmware update is local-only");
#endif
    if(!authenticate(req)) return error(req,"401 Unauthorized","Unauthorized");
    char intent[32]={};
    if(httpd_req_get_hdr_value_str(req,"X-KVM-Update",intent,sizeof(intent))!=ESP_OK || strcmp(intent,"wireless_kvm"))
        return error(req,"400 Bad Request","Explicit firmware-update header required");
    const esp_partition_t *partition=esp_ota_get_next_update_partition(nullptr);
    if(!partition || req->content_len<256 || size_t(req->content_len)>partition->size)
        return error(req,"400 Bad Request","Invalid firmware size");
    sequence_cancel=true;
    xSemaphoreTake(control_mutex,portMAX_DELAY); control_ok=false; update_mode=true;
    cancel_sequence_locked("update_mode");
    absolute_capability.invalidate(wireless::RECONNECT_REQUIRED);
    // An ESP32 reset creates a new UART session. OPEN first establishes it
    // and sends neutral HID reports before the explicit release check.
    const bool released=open_uart_session() && uart_command(wireless::RELEASE);
    xSemaphoreGive(control_mutex);
    if(!released) return error(req,"503 Service Unavailable","Release unconfirmed; reboot before retrying maintenance");
    esp_ota_handle_t handle=0;
    if(esp_ota_begin(partition,req->content_len,&handle)!=ESP_OK) return error(req,"500 Internal Server Error","OTA begin failed");
    char chunk[4096]; size_t remaining=req->content_len;
    const int64_t deadline=esp_timer_get_time()+120000000;
    int64_t progress_at=esp_timer_get_time();
    while(remaining) {
        int n=httpd_req_recv(req,chunk,remaining<sizeof(chunk)?remaining:sizeof(chunk));
        const int64_t now=esp_timer_get_time();
        const bool retryable=n==HTTPD_SOCK_ERR_TIMEOUT || n==MBEDTLS_ERR_SSL_WANT_READ ||
            n==MBEDTLS_ERR_SSL_WANT_WRITE || n==MBEDTLS_ERR_SSL_TIMEOUT;
        if(retryable && now-progress_at<15000000 && now<deadline) {
            vTaskDelay(1);
            continue;
        }
        if(n<=0 || now>=deadline) {
            char message[112];
            snprintf(message,sizeof(message),"OTA receive error %d after %u bytes; active boot image retained",
                n,unsigned(req->content_len-remaining));
            esp_ota_abort(handle); return error(req,"500 Internal Server Error",message);
        }
        if(esp_ota_write(handle,chunk,n)!=ESP_OK) {
            esp_ota_abort(handle); return error(req,"500 Internal Server Error","OTA flash write failed; active boot image retained");
        }
        progress_at=now;
        remaining-=size_t(n);
    }
    if(esp_ota_end(handle)!=ESP_OK) return error(req,"400 Bad Request","Firmware validation failed");
    esp_app_desc_t desc={};
    if(esp_ota_get_partition_description(partition,&desc)!=ESP_OK || strcmp(desc.project_name,"wireless_kvm"))
        return error(req,"400 Bad Request","Wrong firmware project; boot image retained");
    if(esp_ota_set_boot_partition(partition)!=ESP_OK) return error(req,"500 Internal Server Error","Cannot select boot image");
    esp_err_t result=json_reply(req,"{\"updated\":true,\"rebooting\":true}");
    if(xTaskCreate(reboot_task,"ota-reboot",2048,nullptr,3,nullptr)!=pdPASS) {
        vTaskDelay(pdMS_TO_TICKS(1000));
        esp_restart();
    }
    return result;
}
static void network_event(void *,esp_event_base_t base,int32_t id,void *) {
    if(base==IP_EVENT && id==IP_EVENT_STA_GOT_IP) online=true;
    if((base==WIFI_EVENT && id==WIFI_EVENT_STA_DISCONNECTED) ||
       (base==IP_EVENT && id==IP_EVENT_STA_LOST_IP)) {
        online=false; sequence_cancel=true; ++link_epoch;
    }
}
static void safety_task(void *) {
    uint32_t handled_epoch=link_epoch; bool handled_kill=false;
    #if !WK_SETUP_AP
    unsigned cycles=0;
    #endif
    #if WK_TAILNET
    uint32_t handled_tailnet=tailnet_epoch();
    #endif
    for(;;) {
        if(gpio_get_level(GPIO_NUM_0)==0) killed=true;
        if(handled_epoch!=link_epoch || (killed && !handled_kill)) {
            handled_epoch=link_epoch; handled_kill=killed; sequence_cancel=true;
            xSemaphoreTake(control_mutex,portMAX_DELAY); control_ok=false;
            absolute_capability.invalidate(wireless::RECONNECT_REQUIRED);
            const bool running=player.running(); cancel_sequence_locked(killed ? "kill_switch" : "link_epoch");
            if(!running) release_uart();
            xSemaphoreGive(control_mutex);
        }
        #if WK_TAILNET
        // Tunnel authority ended: clean up only if the CURRENT session is the
        // tailnet one that lost it, rechecked under control_mutex, exactly once.
        const uint32_t tailnet_now=tailnet_epoch();
        const bool lease=lease_lost.exchange(false);
        if(tailnet_now!=handled_tailnet || lease) {
            handled_tailnet=tailnet_now;
            xSemaphoreTake(control_mutex,portMAX_DELAY);
            if(tailnet_cleanup_needed(session_binding,session_cleaned) ||
                    (lease && !control_ok && tailnet::lease_revokes(session_binding,session_cleaned))) {
                session_cleaned=true; sequence_cancel=true; handled_epoch=++link_epoch; control_ok=false;
                absolute_capability.invalidate(wireless::RECONNECT_REQUIRED);
                const bool running=player.running(); cancel_sequence_locked("tailnet");
                if(!running) release_uart();
            }
            xSemaphoreGive(control_mutex);
        }
        #endif
        #if !WK_SETUP_AP
        if(!online && ++cycles%50==0) esp_wifi_connect();
        #endif
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}
extern "C" void app_main() {
    esp_log_level_set("*",ESP_LOG_WARN); // no SSIDs, typed reports or credentials logged
    random_hex(boot_id); uart_session=esp_random(); if(!uart_session) uart_session=1;
    control_mutex=xSemaphoreCreateMutex(); configASSERT(control_mutex);
    player_ready=xSemaphoreCreateBinary(); configASSERT(player_ready);
    sequence_body=(uint8_t*)heap_caps_malloc(sequence::MAX_BODY,MALLOC_CAP_8BIT); configASSERT(sequence_body);
    esp_timer_create_args_t timer={}; timer.callback=notify_waiter; timer.arg=&player_waiter; timer.name="sequence-wait";
    ESP_ERROR_CHECK(esp_timer_create(&timer,&player_timer));
    timer.arg=&uart_waiter; timer.name="uart-wait"; ESP_ERROR_CHECK(esp_timer_create(&timer,&uart_timer));
    uart_config_t uart={}; uart.baud_rate=38400; uart.data_bits=UART_DATA_8_BITS;
    uart.parity=UART_PARITY_DISABLE; uart.stop_bits=UART_STOP_BITS_1;
    uart.flow_ctrl=UART_HW_FLOWCTRL_DISABLE; uart.source_clk=UART_SCLK_DEFAULT;
    ESP_ERROR_CHECK(uart_param_config(UART_NUM_1,&uart));
    ESP_ERROR_CHECK(uart_set_pin(UART_NUM_1,WK_UART_TX_GPIO,WK_UART_RX_GPIO,UART_PIN_NO_CHANGE,UART_PIN_NO_CHANGE));
    ESP_ERROR_CHECK(uart_driver_install(UART_NUM_1,512,0,0,nullptr,0));
    ESP_ERROR_CHECK(uart_set_rx_full_threshold(UART_NUM_1,28));
    gpio_config_t pin={}; pin.pin_bit_mask=1ULL<<GPIO_NUM_0; pin.mode=GPIO_MODE_INPUT; pin.pull_up_en=GPIO_PULLUP_ENABLE;
    ESP_ERROR_CHECK(gpio_config(&pin));
    ESP_ERROR_CHECK(nvs_flash_init()); // never automatically erase existing NVS
    video_init();
    if(
#if !WK_SETUP_AP
       !strlen(WK_SSID) ||
#endif
       strlen(WK_TOKEN)!=64 || !strlen(WK_CERT) || !strlen(WK_KEY)) {
        ESP_LOGW("wireless","Unprovisioned build: network and control disabled"); return;
    }
    ESP_ERROR_CHECK(esp_netif_init()); ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_t *netif=esp_netif_create_default_wifi_sta();
#if !WK_SETUP_AP
    if(strlen(WK_IP)) {
        esp_netif_ip_info_t ip={};
        ESP_ERROR_CHECK(esp_netif_str_to_ip4(WK_IP,&ip.ip));
        ESP_ERROR_CHECK(esp_netif_str_to_ip4(WK_GATEWAY,&ip.gw));
        ESP_ERROR_CHECK(esp_netif_str_to_ip4(WK_NETMASK,&ip.netmask));
        ESP_ERROR_CHECK(esp_netif_dhcpc_stop(netif)); ESP_ERROR_CHECK(esp_netif_set_ip_info(netif,&ip));
        (void)station_dns::set(netif,WK_DNS); // Keep LAN OTA available if only DNS configuration fails.
    }
#endif
    wifi_init_config_t init=WIFI_INIT_CONFIG_DEFAULT(); ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM)); // preserve original stored settings
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT,ESP_EVENT_ANY_ID,network_event,nullptr));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT,IP_EVENT_STA_GOT_IP,network_event,nullptr));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT,IP_EVENT_STA_LOST_IP,network_event,nullptr));
#if WK_SETUP_AP
    netsetup_start(netif);
#else
    wifi_config_t wifi={}; strlcpy((char*)wifi.sta.ssid,WK_SSID,sizeof(wifi.sta.ssid));
    strlcpy((char*)wifi.sta.password,WK_PASSWORD,sizeof(wifi.sta.password));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA)); ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA,&wifi));
    ESP_ERROR_CHECK(esp_wifi_start()); ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE)); ESP_ERROR_CHECK(esp_wifi_connect());
#endif
#if WK_TAILNET
    tailnet_start(); // no-op unless configured; MicroLink starts once the station has an address
#endif
    configASSERT(xTaskCreate(player_task,"sequence-player",4096,nullptr,5,nullptr)==pdPASS);
    configASSERT(xTaskCreate(safety_task,"input-safety",4096,nullptr,6,nullptr)==pdPASS);
    httpd_ssl_config_t cfg=HTTPD_SSL_CONFIG_DEFAULT();
    cfg.servercert=(const uint8_t*)WK_CERT; cfg.servercert_len=strlen(WK_CERT)+1;
    cfg.prvtkey_pem=(const uint8_t*)WK_KEY; cfg.prvtkey_len=strlen(WK_KEY)+1;
    cfg.httpd.max_uri_handlers=12;
    cfg.httpd.max_open_sockets=2; cfg.httpd.lru_purge_enable=true;
    cfg.httpd.recv_wait_timeout=2; cfg.httpd.send_wait_timeout=2;
    cfg.httpd.stack_size=16384; cfg.tls_handshake_timeout_ms=3000;
    httpd_handle_t server=nullptr; ESP_ERROR_CHECK(httpd_ssl_start(&server,&cfg));
    const struct {const char *path; httpd_method_t method; esp_err_t (*handler)(httpd_req_t*);} routes[]={
        {"/status",HTTP_GET,status_handler},{"/frame",HTTP_GET,frame_handler},{"/frames",HTTP_GET,frames_handler},
        {"/sequence",HTTP_POST,sequence_post_handler},{"/sequence",HTTP_GET,sequence_get_handler},
        {"/connect",HTTP_POST,connect_handler},{"/command",HTTP_POST,command_handler},
        {"/release",HTTP_POST,release_handler},{"/ota",HTTP_POST,ota_handler},
#ifdef WK_D7_HD_TRIAL
#if WK_D7_PACKET_TRACE
        {"/d7-trace",HTTP_GET,d7_trace_handler},
#endif
        {"/d7-mode",HTTP_POST,d7_mode_handler},
#endif
    };
    for(const auto &route:routes) {
        httpd_uri_t uri={}; uri.uri=route.path; uri.method=route.method; uri.handler=route.handler;
        ESP_ERROR_CHECK(httpd_register_uri_handler(server,&uri));
    }
}
