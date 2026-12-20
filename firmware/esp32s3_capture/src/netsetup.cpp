#include "netsetup.h"
#if WK_SETUP_AP
#include "netplan.h"
#include "station_dns.h"
#include <atomic>
#include <cstdio>
#include <cstring>
#include "esp_event.h"
#include "esp_http_server.h"
#include "esp_mac.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "lwip/sockets.h"
#include "mbedtls/sha256.h"
#include "nvs.h"

namespace {
static esp_netif_t *station, *access_point;
static SemaphoreHandle_t mutex;
struct StationEvent { int kind; uint64_t at; };
static QueueHandle_t station_events;
static netplan::Networks networks;
static netplan::Plan plan(0,false,0,false);
static httpd_handle_t server=nullptr;
static std::atomic<bool> ap_online(false),scan_done(false),resync_station(false);
static std::atomic<int> published_index(-1);
static std::atomic<unsigned> published_count(0);
static char scanned[12][33]={}; static unsigned scanned_count=0;
static bool allow_setup=false;
static uint64_t now_ms() { return uint64_t(esp_timer_get_time()/1000); }
static bool has_compiled() { return strlen(WK_SSID)>0 && strlen(WK_SSID)<=32; }

// All persisted data belongs to this namespace/key. No NVS partition erasure.
static void load_networks() {
    nvs_handle_t handle;
    if(nvs_open("pk_wifi",NVS_READONLY,&handle)!=ESP_OK) return;
    netplan::Saved blob; size_t size=sizeof(blob);
    if(nvs_get_blob(handle,"networks",&blob,&size)==ESP_OK) netplan::restore(blob,size,networks);
    nvs_close(handle);
}
static bool store_networks(const netplan::Networks &value) {
    nvs_handle_t handle;
    if(nvs_open("pk_wifi",NVS_READWRITE,&handle)!=ESP_OK) return false;
    netplan::Saved blob; blob.count=value.count; memcpy(blob.entries,value.entries,sizeof(blob.entries));
    const bool ok=nvs_set_blob(handle,"networks",&blob,sizeof(blob))==ESP_OK && nvs_commit(handle)==ESP_OK;
    nvs_close(handle); return ok;
}
static netplan::Network network(int index) { // Caller holds mutex.
    netplan::Network value;
    if(index==0) {
        memcpy(value.ssid,WK_SSID,strlen(WK_SSID));
        strlcpy(value.password,WK_PASSWORD,sizeof(value.password));
    } else if(index>0 && unsigned(index)<=networks.count) value=networks.entries[index-1];
    return value;
}
static void event(void *,esp_event_base_t base,int32_t id,void *) {
    int kind=0;
    if(base==IP_EVENT && id==IP_EVENT_STA_GOT_IP) kind=1;
    if(base==WIFI_EVENT && id==WIFI_EVENT_STA_DISCONNECTED) kind=2;
    if(kind) {
        const StationEvent change={kind,now_ms()};
        if(xQueueSend(station_events,&change,0)!=pdTRUE) resync_station=true;
    }
    if(base==WIFI_EVENT && id==WIFI_EVENT_SCAN_DONE) scan_done=true;
}
static bool configure_ip(int index) {
    const esp_err_t stop=esp_netif_dhcpc_stop(station);
    if(stop!=ESP_OK && stop!=ESP_ERR_ESP_NETIF_DHCP_ALREADY_STOPPED) return false;
    esp_netif_ip_info_t ip={};
    if(index==0 && strlen(WK_IP)) {
        if(esp_netif_str_to_ip4(WK_IP,&ip.ip)!=ESP_OK || esp_netif_str_to_ip4(WK_GATEWAY,&ip.gw)!=ESP_OK ||
           esp_netif_str_to_ip4(WK_NETMASK,&ip.netmask)!=ESP_OK) return false;
        if(esp_netif_set_ip_info(station,&ip)!=ESP_OK) return false;
        (void)station_dns::set(station,WK_DNS); // DNS failure must not remove the LAN recovery route.
        return true;
    }
    if(esp_netif_set_ip_info(station,&ip)!=ESP_OK) return false;
    const esp_err_t start=esp_netif_dhcpc_start(station);
    return start==ESP_OK || start==ESP_ERR_ESP_NETIF_DHCP_ALREADY_STARTED;
}
static void attempt(int index,const netplan::Network &value) {
    esp_wifi_scan_stop(); esp_wifi_disconnect();
    if(!configure_ip(index)) return;
    wifi_config_t config={}; netplan::Wiper wipe_pw(config.sta.password,sizeof(config.sta.password));
    memcpy(config.sta.ssid,value.ssid,strlen(value.ssid));
    memcpy(config.sta.password,value.password,strlen(value.password));
    if(esp_wifi_set_config(WIFI_IF_STA,&config)==ESP_OK) esp_wifi_connect();
}
static bool configure_ap() {
    if(!netplan::valid_token(WK_TOKEN)) return false;
#ifdef WK_BUILD_CHECK
    return false;
#else
    const char prefix[]="pocket-agent-setup:";
    char material[sizeof(prefix)-1+64]; uint8_t digest[32],mac[6];
    netplan::Wiper wipe_material(material,sizeof(material)), wipe_digest(digest,sizeof(digest));
    memcpy(material,prefix,sizeof(prefix)-1); memcpy(material+sizeof(prefix)-1,WK_TOKEN,64);
    if(mbedtls_sha256((const unsigned char*)material,sizeof(material),digest,0)!=0) return false;
    wifi_config_t ap={}; netplan::Wiper wipe_ap_pw(ap.ap.password,sizeof(ap.ap.password));
    if(esp_base_mac_addr_get(mac)!=ESP_OK && esp_efuse_mac_get_default(mac)!=ESP_OK) return false;
    snprintf((char*)ap.ap.ssid,sizeof(ap.ap.ssid),"PocketAgent-%02x%02x",mac[4],mac[5]);
    for(unsigned i=0;i<8;++i) snprintf((char*)ap.ap.password+i*2,3,"%02x",digest[i]);
    ap.ap.ssid_len=strlen((const char*)ap.ap.ssid); ap.ap.authmode=WIFI_AUTH_WPA2_PSK;
    ap.ap.max_connection=2; ap.ap.channel=1;
    // Provision the secure AP configuration before starting the radio, then stay STA.
    if(esp_wifi_set_mode(WIFI_MODE_APSTA)!=ESP_OK || esp_wifi_set_config(WIFI_IF_AP,&ap)!=ESP_OK) return false;
    return true;
#endif
}

static esp_err_t page_handler(httpd_req_t *);
static esp_err_t save_handler(httpd_req_t *);
static esp_err_t forget_handler(httpd_req_t *);
static esp_err_t state_handler(httpd_req_t *);
static bool sockaddr_ipv4(const sockaddr_storage &address,socklen_t length,uint32_t &out) {
    if(address.ss_family==AF_INET && length>=socklen_t(sizeof(sockaddr_in))) {
        const auto *in=reinterpret_cast<const sockaddr_in*>(&address);
        return netplan::extract_ipv4(4,&in->sin_addr.s_addr,4,out);
    }
    if(address.ss_family==AF_INET6 && length>=socklen_t(sizeof(sockaddr_in6))) {
        const auto *in6=reinterpret_cast<const sockaddr_in6*>(&address);
        return netplan::extract_ipv4(6,&in6->sin6_addr,16,out);
    }
    return false;
}
static bool ap_request(httpd_req_t *req,esp_netif_ip_info_t *ap_out=nullptr) {
    if(!ap_online || !access_point) return false;
    const int fd=httpd_req_to_sockfd(req);
    sockaddr_storage local={}, peer={};
    socklen_t local_len=sizeof(local), peer_len=sizeof(peer);
    uint32_t local_ip=0, peer_ip=0;
    esp_netif_ip_info_t ap={};
    const bool ok=getsockname(fd,reinterpret_cast<sockaddr*>(&local),&local_len)==0 &&
        getpeername(fd,reinterpret_cast<sockaddr*>(&peer),&peer_len)==0 &&
        sockaddr_ipv4(local,local_len,local_ip) && sockaddr_ipv4(peer,peer_len,peer_ip) &&
        esp_netif_get_ip_info(access_point,&ap)==ESP_OK &&
        netplan::ap_peer_allowed(local_ip,peer_ip,ap.ip.addr,ap.netmask.addr,ap_online.load());
    if(ok && ap_out) *ap_out=ap;
    return ok;
}
static bool ap_post_origin_ok(httpd_req_t *req,const esp_netif_ip_info_t &ap) {
    char ap_ip[16]={}; netplan::format_ipv4(ap.ip.addr,ap_ip);
    char host[32]={}, origin[64]={}, referer[128]={}, fetch_site[24]={};
    if(httpd_req_get_hdr_value_str(req,"Host",host,sizeof(host))!=ESP_OK) return false;
    const esp_err_t origin_err=httpd_req_get_hdr_value_str(req,"Origin",origin,sizeof(origin));
    if(origin_err!=ESP_OK && origin_err!=ESP_ERR_NOT_FOUND) return false;
    const esp_err_t referer_err=httpd_req_get_hdr_value_str(req,"Referer",referer,sizeof(referer));
    if(referer_err!=ESP_OK && referer_err!=ESP_ERR_NOT_FOUND) return false;
    const esp_err_t fetch_err=httpd_req_get_hdr_value_str(req,"Sec-Fetch-Site",fetch_site,sizeof(fetch_site));
    if(fetch_err==ESP_OK) { if(strcmp(fetch_site,"same-origin")!=0) return false; }
    else if(fetch_err!=ESP_ERR_NOT_FOUND) return false;
    return netplan::same_origin_post(host,origin_err==ESP_OK?origin:nullptr,
        referer_err==ESP_OK?referer:nullptr,ap_ip);
}
static esp_err_t reply_error(httpd_req_t *req,const char *status,const char *message) {
    httpd_resp_set_status(req,status); httpd_resp_set_type(req,"text/plain");
    httpd_resp_set_hdr(req,"Cache-Control","no-store"); return httpd_resp_sendstr(req,message);
}
static bool form_body(httpd_req_t *req,bool forget,netplan::Form &form) {
    if(req->content_len<=0 || req->content_len>512) return false;
    char type[80]={},body[513]; netplan::Wiper wipe_body(body,sizeof(body));
    const char expected[]="application/x-www-form-urlencoded";
    if(httpd_req_get_hdr_value_str(req,"Content-Type",type,sizeof(type))!=ESP_OK ||
       strncmp(type,expected,sizeof(expected)-1) || (type[sizeof(expected)-1] && type[sizeof(expected)-1]!=';')) return false;
    size_t received=0;
    while(received<size_t(req->content_len)) {
        const int n=httpd_req_recv(req,body+received,req->content_len-received);
        if(n<=0) return false;
        received+=size_t(n);
    }
    return netplan::parse_form(body,received,forget,form);
}
static const char *network_name(int index) { // Caller holds mutex.
    if(index==0) return WK_SSID;
    return index>0 && unsigned(index)<=networks.count ? networks.entries[index-1].ssid : "";
}
static void current_ip(char *out,size_t size) { // Caller holds mutex.
    esp_netif_ip_info_t ip={};
    if(plan.connected && esp_netif_get_ip_info(station,&ip)==ESP_OK)
        snprintf(out,size,IPSTR,IP2STR(&ip.ip));
    else snprintf(out,size,"0.0.0.0");
}
static esp_err_t page_handler(httpd_req_t *req) {
    if(!ap_request(req)) return reply_error(req,"403 Forbidden","Setup is available on the setup access point only");
    static char page[8192]; // One plain-HTTP task; keep it off that task's stack.
    netplan::Text html(page,sizeof(page));
    html.append("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        "<title>Pocket Agent Wi-Fi setup</title><style>body{font:16px system-ui;max-width:40rem;margin:2rem auto;padding:0 1rem}"
        "label,input,button{display:block;margin:.6rem 0}input{padding:.5rem;width:90%}button{padding:.5rem 1rem}"
        "li form{display:inline-block;margin-left:1rem}</style><h1>Pocket Agent Wi-Fi setup</h1>");
    xSemaphoreTake(mutex,portMAX_DELAY);
    if(plan.connected) {
        char ip[20]; current_ip(ip,sizeof(ip));
        html.append("<p>Connected to <strong>"); html.html(network_name(plan.active));
        html.append("</strong>. Station address: <code>"); html.html(ip);
        html.append("</code>. This setup access point closes 60 seconds after connection.</p>");
    } else html.append("<p>Waiting for a station connection. Saved networks keep retrying while setup is open.</p>");
    html.append("<p><a href='/'>Refresh status</a> &middot; <a href='/state'>Connection state (JSON)</a></p>");
    if(has_compiled()) { html.append("<p>Compiled network (0, read-only): "); html.html(WK_SSID); html.append("</p>"); }
    html.append("<h2>Save a network</h2><form method=post action='/save' accept-charset='UTF-8'>"
        "<label>SSID (1–32 bytes)<input name=ssid list=networks required autocomplete=off></label>"
        "<datalist id=networks>");
    for(unsigned i=0;i<scanned_count;++i) { html.append("<option value=\""); html.html(scanned[i]); html.append("\"></option>"); }
    html.append("</datalist><label>WPA2 password (8–63 ASCII characters; blank for open networks)"
        "<input type=password name=password minlength=8 maxlength=63 autocomplete=off></label>"
        "<button>Save and connect</button></form><h2>Stored networks</h2><ol>");
    for(unsigned i=0;i<networks.count;++i) {
        char index[12]; snprintf(index,sizeof(index),"%u",i+1);
        html.append("<li>"); html.html(networks.entries[i].ssid);
        html.append("<form method=post action='/forget'><input type=hidden name=index value='"); html.append(index);
        html.append("'><button>Forget</button></form></li>");
    }
    xSemaphoreGive(mutex);
    html.append("</ol><p>Up to four stored networks. Saving an existing name replaces its password. "
        "Use certificate pinning on the controller when the station address changes.</p></html>");
    if(!html.ok) return reply_error(req,"500 Internal Server Error","Setup page unavailable");
    httpd_resp_set_type(req,"text/html; charset=utf-8"); httpd_resp_set_hdr(req,"Cache-Control","no-store");
    httpd_resp_set_hdr(req,"Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'");
    return httpd_resp_send(req,page,html.used);
}
static esp_err_t redirect(httpd_req_t *req) {
    httpd_resp_set_status(req,"303 See Other"); httpd_resp_set_hdr(req,"Location","/");
    httpd_resp_set_hdr(req,"Cache-Control","no-store"); return httpd_resp_sendstr(req,"Saved");
}
static esp_err_t save_handler(httpd_req_t *req) {
    esp_netif_ip_info_t ap={};
    if(!ap_request(req,&ap)) return reply_error(req,"403 Forbidden","Setup is available on the setup access point only");
    if(!ap_post_origin_ok(req,ap)) return reply_error(req,"403 Forbidden","Cross-origin setup request refused");
    netplan::Form form; netplan::Wiper wipe_password(form.network.password,sizeof(form.network.password));
    if(!form_body(req,false,form) || !strcmp(form.network.ssid,WK_SSID))
        return reply_error(req,"400 Bad Request","Invalid network or compiled network is read-only");
    xSemaphoreTake(mutex,portMAX_DELAY);
    netplan::Networks candidate=networks; netplan::Wiper wipe_candidate(&candidate,sizeof(candidate));
    const int index=candidate.save(form.network.ssid,form.network.password);
    if(index<0 || !store_networks(candidate)) {
        xSemaphoreGive(mutex);
        return reply_error(req,index<0?"409 Conflict":"500 Internal Server Error",index<0?"Four networks are already stored":"Could not store network");
    }
    networks=candidate; const uint64_t now=now_ms();
    plan.networks(has_compiled(),networks.count,now); plan.request(index,now);
    published_count=networks.count; xSemaphoreGive(mutex);
    return redirect(req);
}
static esp_err_t forget_handler(httpd_req_t *req) {
    esp_netif_ip_info_t ap={};
    if(!ap_request(req,&ap)) return reply_error(req,"403 Forbidden","Setup is available on the setup access point only");
    if(!ap_post_origin_ok(req,ap)) return reply_error(req,"403 Forbidden","Cross-origin setup request refused");
    netplan::Form form;
    if(!form_body(req,true,form)) return reply_error(req,"400 Bad Request","Invalid stored-network index");
    xSemaphoreTake(mutex,portMAX_DELAY);
    netplan::Networks candidate=networks; netplan::Wiper wipe_candidate(&candidate,sizeof(candidate));
    if(!candidate.forget(form.index)) {
        xSemaphoreGive(mutex); return reply_error(req,"404 Not Found","Stored network not found");
    }
    if(!store_networks(candidate)) {
        xSemaphoreGive(mutex); return reply_error(req,"500 Internal Server Error","Could not remove network");
    }
    networks=candidate; plan.networks(has_compiled(),networks.count,now_ms());
    published_count=networks.count; xSemaphoreGive(mutex); return redirect(req);
}
static esp_err_t state_handler(httpd_req_t *req) {
    if(!ap_request(req)) return reply_error(req,"403 Forbidden","Setup is available on the setup access point only");
    char out[320],ip[20]; netplan::Text json(out,sizeof(out));
    xSemaphoreTake(mutex,portMAX_DELAY); current_ip(ip,sizeof(ip));
    json.append(plan.connected?"{\"connected\":true,\"ssid\":":"{\"connected\":false,\"ssid\":");
    json.json(plan.connected?network_name(plan.active):""); json.append(",\"ip\":"); json.json(ip); json.append("}");
    xSemaphoreGive(mutex);
    if(!json.ok) return reply_error(req,"500 Internal Server Error","Connection state unavailable");
    httpd_resp_set_type(req,"application/json"); httpd_resp_set_hdr(req,"Cache-Control","no-store");
    return httpd_resp_send(req,out,json.used);
}
static bool start_ap() {
    if(!allow_setup || esp_wifi_set_mode(WIFI_MODE_APSTA)!=ESP_OK) return false;
    httpd_config_t config=HTTPD_DEFAULT_CONFIG();
    config.server_port=80; config.ctrl_port=32769; config.max_uri_handlers=4;
    config.max_open_sockets=2; config.lru_purge_enable=true; config.stack_size=6144;
    config.recv_wait_timeout=2; config.send_wait_timeout=2;
    if(httpd_start(&server,&config)!=ESP_OK) { esp_wifi_set_mode(WIFI_MODE_STA); return false; }
    const struct { const char *path; httpd_method_t method; esp_err_t (*handler)(httpd_req_t*); } routes[]={
        {"/",HTTP_GET,page_handler},{"/save",HTTP_POST,save_handler},
        {"/forget",HTTP_POST,forget_handler},{"/state",HTTP_GET,state_handler}
    };
    for(const auto &route:routes) {
        httpd_uri_t uri={}; uri.uri=route.path; uri.method=route.method; uri.handler=route.handler;
        if(httpd_register_uri_handler(server,&uri)!=ESP_OK) {
            httpd_stop(server); server=nullptr; esp_wifi_set_mode(WIFI_MODE_STA); return false;
        }
    }
    ap_online=true; return true; // APSTA automatically follows the associated STA channel.
}
static void stop_ap() {
    ap_online=false;
    if(server) { httpd_stop(server); server=nullptr; }
    esp_wifi_set_mode(WIFI_MODE_STA);
}
static void collect_scan() {
    static wifi_ap_record_t records[12]; uint16_t count=12;
    const bool ok=esp_wifi_scan_get_ap_records(&count,records)==ESP_OK;
    xSemaphoreTake(mutex,portMAX_DELAY);
    scanned_count=0;
    if(ok) for(unsigned i=0;i<count && i<12;++i) {
        const char *ssid=(const char*)records[i].ssid;
        if(!*ssid) continue;
        bool duplicate=false;
        for(unsigned j=0;j<scanned_count;++j) if(!strcmp(scanned[j],ssid)) duplicate=true;
        if(!duplicate) { memcpy(scanned[scanned_count],ssid,32); scanned[scanned_count++][32]=0; }
    }
    plan.scan_result(now_ms()); xSemaphoreGive(mutex);
}
static void worker(void *) {
    for(;;) {
        if(scan_done.exchange(false)) collect_scan();
        const uint64_t now=now_ms();
        xSemaphoreTake(mutex,portMAX_DELAY);
        StationEvent change;
        while(xQueueReceive(station_events,&change,0)==pdTRUE) {
            if(change.kind==2) plan.disconnected(change.at);
            else if(plan.active>=0) plan.got_ip(change.at);
        }
        const bool resync=resync_station.exchange(false);
        if(plan.connected || resync) {
            wifi_ap_record_t associated={}; netplan::Network expected=network(plan.active);
            netplan::Wiper wipe_expected(expected.password,sizeof(expected.password));
            esp_netif_ip_info_t ip={};
            const bool connected=plan.active>=0 && esp_wifi_sta_get_ap_info(&associated)==ESP_OK &&
                !strncmp((const char*)associated.ssid,expected.ssid,32) &&
                esp_netif_get_ip_info(station,&ip)==ESP_OK && ip.ip.addr;
            if(!connected) plan.disconnected(now);
            else if(resync) plan.got_ip(now);
        }
        const netplan::Actions action=plan.tick(now);
        netplan::Network selected; netplan::Wiper wipe_selected(selected.password,sizeof(selected.password));
        if(action.attempt>=0) selected=network(action.attempt);
        published_index=plan.active; published_count=networks.count;
        xSemaphoreGive(mutex);
        if(action.raise_ap && !start_ap()) {
            xSemaphoreTake(mutex,portMAX_DELAY); plan.ap_failed(now); xSemaphoreGive(mutex);
        }
        if(action.drop_ap) stop_ap();
        if(action.scan) {
            esp_wifi_disconnect();
            wifi_scan_config_t scan={}; scan.show_hidden=true;
            if(esp_wifi_scan_start(&scan,false)!=ESP_OK) {
                xSemaphoreTake(mutex,portMAX_DELAY); plan.scan_result(now); xSemaphoreGive(mutex);
            }
        }
        if(action.attempt>=0) attempt(action.attempt,selected);
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}
} // namespace

void netsetup_start(esp_netif_t *sta) {
    station=sta; mutex=xSemaphoreCreateMutex(); configASSERT(mutex);
    station_events=xQueueCreate(16,sizeof(StationEvent)); configASSERT(station_events);
    load_networks(); allow_setup=configure_ap();
    if(allow_setup) { access_point=esp_netif_create_default_wifi_ap(); configASSERT(access_point); }
    plan=netplan::Plan(0,has_compiled(),networks.count,allow_setup);
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT,ESP_EVENT_ANY_ID,event,nullptr));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT,IP_EVENT_STA_GOT_IP,event,nullptr));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA)); ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));
    configASSERT(xTaskCreate(worker,"net-setup",6144,nullptr,4,nullptr)==pdPASS);
}
void netsetup_status(char *out,size_t capacity) {
    snprintf(out,capacity,"{\"active\":%d,\"setup_ap\":%s,\"stored\":%u}",
        published_index.load(),ap_online?"true":"false",published_count.load());
}
#endif
