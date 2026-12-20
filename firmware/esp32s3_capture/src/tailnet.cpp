// Optional Tailscale endpoint: MicroLink lifecycle, authority monitor, lwIP
// input hooks and policy wrappers. Decisions live in tailnet_guard.h (tested
// natively); this file only gathers inputs and applies verdicts.
#include "settings.h"
#include "d7_trial.h"
#include "tailnet.h"
#include "station_dns.h"
#include "tailnet_hook/tailnet_lwip_hooks.h"
#include "sdkconfig.h"
#include <atomic>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <sys/time.h>
#include "cJSON.h"
#include "esp_netif.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "lwip/ip_addr.h"
#include "lwip/netif.h"
#include "lwip/pbuf.h"
#include "lwip/sockets.h"
#include "microlink.h"
#include "nvs.h"
extern "C" {
#include "ml_policy.h"
}

#if !WK_TAILNET
#error "tailnet.cpp belongs to the esp32s3_capture_tailnet* profiles only"
#endif
#if defined(CONFIG_ML_ENABLE_CONFIG_HTTPD) || defined(CONFIG_ML_ENABLE_CELLULAR) || \
    defined(CONFIG_ML_ENABLE_NET_SWITCH) || defined(CONFIG_ML_ZERO_COPY_WG)
#error "Pocket tailnet forbids MicroLink's config web server, cellular, network switching and zero-copy receive"
#endif
#if !defined(CONFIG_MBEDTLS_HAVE_TIME_DATE) || !defined(CONFIG_LWIP_HOOK_IP6_INPUT_CUSTOM)
#error "Tailnet profile needs certificate date checks and the custom IPv6 input hook (sdkconfig.tailnet.defaults)"
#endif
#if defined(WK_D7_HD_TRIAL) && (WK_D7_PACKET_TRACE || !defined(WK_D7_USB_MPS) || WK_D7_USB_MPS != 700)
#error "HD tailnet requires trace-disabled D7 fast capture (MPS700); use the tailnet_hd profile"
#endif

namespace {
constexpr const char *NVS_SPACE="pk_tailnet"; // own namespace; MicroLink's identity is never touched
tailnet::Gate gate;
microlink_t *ml=nullptr;
SemaphoreHandle_t probe_mutex=nullptr;
uint8_t controller_key[32]; bool controller_key_known=false; // probe_mutex
char auth_key[128];                  // owned by tailnet_start() until start, then ml_coord_task only
std::atomic<bool> enrolled(false), auth_key_wiped(false);
void wipe_auth_key() {
    volatile unsigned char *key=reinterpret_cast<volatile unsigned char*>(auth_key);
    for(size_t i=0;i<sizeof(auth_key);++i) key[i]=0;
}
// Diagnostic only: 0 disabled, 1 init failed, 2 waiting, 3 start failed, 4 started.
std::atomic<unsigned> start_stage(0);
std::atomic<int> start_error(0), last_state(-1);
std::atomic<uint32_t> drops_tunnel(0), drops_lan(0), drops_ipv6(0);

bool from_wg(const struct netif *n) { return n && n->name[0]=='w' && n->name[1]=='g'; }

tailnet::Route route_of(int fd,uint32_t *local) {
    struct sockaddr_storage address={}; socklen_t length=sizeof(address);
    if(getsockname(fd,(struct sockaddr*)&address,&length)!=0) return tailnet::Route::UNKNOWN;
    uint8_t bytes[16]={}; int family=0; size_t size=0;
    if(address.ss_family==AF_INET) {
        memcpy(bytes,&((struct sockaddr_in*)&address)->sin_addr.s_addr,4); family=4; size=4;
    } else if(address.ss_family==AF_INET6) {
        memcpy(bytes,&((struct sockaddr_in6*)&address)->sin6_addr,16); family=6; size=16;
    }
    if(local) *local=family==4 ? tailnet::be32(bytes) : tailnet::be32(bytes+12);
    return tailnet::local_route(true,family,bytes,size);
}

// MicroLink's peer table is read without its lock; a torn key can only make
// ml_policy_rx refuse (deny), never grant.
bool find_controller_key() {
    controller_key_known=false;
    const uint32_t controller=gate.controller();
    const int count=microlink_get_peer_count(ml);
    for(int i=0;i<count && !controller_key_known;++i) {
        microlink_peer_info_t info={};
        if(microlink_get_peer_info(ml,i,&info)==ESP_OK && info.vpn_ip==controller) {
            memcpy(controller_key,info.public_key,sizeof(controller_key)); controller_key_known=true;
        }
    }
    return controller_key_known;
}
// Ask the real PacketFilter whether the controller may open local:443 now.
bool policy_grants(uint32_t local) {
    uint8_t syn[40]; tailnet::make_probe_syn(syn,gate.controller(),local,tailnet::KVM_PORT);
    struct pbuf *p=pbuf_alloc_reference(syn,sizeof(syn),PBUF_ROM);
    if(!p) return false;
    const bool ok=ml_policy_authority_active() && ml_policy_rx(p,controller_key);
    pbuf_free(p); return ok;
}
bool probe(bool rescan) {
    if(!ml || !probe_mutex) return false;
    const uint32_t local=microlink_get_vpn_ip(ml);
    if(!tailnet::in_tailnet_range(local)) return false;
    xSemaphoreTake(probe_mutex,portMAX_DELAY);
    bool ok=(rescan || !controller_key_known ? find_controller_key() : true) && policy_grants(local);
    if(!ok && !rescan && find_controller_key()) ok=policy_grants(local); // rotated key
    xSemaphoreGive(probe_mutex);
    return ok;
}

// No proactive socket closing: httpd's client list cannot be bound to a
// connection identity from this task (fd reuse). A revoked tunnel socket gets
// no packets through the guard and no authority; the server's LRU purge frees it.
void finish_enrollment() {
    nvs_handle_t handle;
    if(nvs_open(NVS_SPACE,NVS_READWRITE,&handle)!=ESP_OK) return;
    const esp_err_t erased=nvs_erase_key(handle,"auth_key");
    const bool ok=(erased==ESP_OK || erased==ESP_ERR_NVS_NOT_FOUND) &&
        nvs_set_u8(handle,"enrolled",1)==ESP_OK && nvs_commit(handle)==ESP_OK;
    nvs_close(handle);
    if(!ok) return;
    // Do not zero auth_key[] from the monitor task while ml_coord_task holds its
    // pointer; ml_coord_task wipes auth_key[] synchronously in __wrap_ml_policy_apply().
    enrolled=true;
}

void on_state(microlink_t *,microlink_state_t state,void *) {
    last_state.store(int(state));
    if(state!=ML_STATE_CONNECTED) gate.disarm(); // coordinator task: atomics only
}

bool station_ready() {
    esp_netif_t *station=esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
    esp_netif_ip_info_t ip={};
    return station && esp_netif_get_ip_info(station,&ip)==ESP_OK && ip.ip.addr;
}

void monitor(void *) {
    while(!station_ready()) vTaskDelay(pdMS_TO_TICKS(250));
    const esp_err_t result=microlink_start(ml);
    start_error.store(result);
    if(result!=ESP_OK) { start_stage=3; vTaskDelete(nullptr); return; } // never arms
    start_stage=4;
    unsigned enroll_tries=0;
    for(;;) {
        tailnet::Observation o;
        o.generation=gate.generation(); o.configured=true;
        o.connected=microlink_is_connected(ml); o.local=microlink_get_vpn_ip(ml);
        o.fresh=ml_policy_authority_active();
        o.permitted=o.connected && o.fresh && probe(!gate.armed());
        gate.observe(o);
        if(o.connected && !enrolled && enroll_tries<5) { ++enroll_tries; finish_enrollment(); }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}

// MapResponse.ControlTime arrives over the Noise-authenticated control channel.
void seed_clock(const cJSON *map) {
    const cJSON *value=cJSON_IsObject(map) ? cJSON_GetObjectItemCaseSensitive(map,"ControlTime") : nullptr;
    int64_t control=0;
    if(!cJSON_IsString(value) || !tailnet::parse_utc(value->valuestring,control)) return;
    struct timeval now={}; gettimeofday(&now,nullptr);
    if(!tailnet::should_set_clock(now.tv_sec,control)) return;
    struct timeval set={}; set.tv_sec=time_t(control); settimeofday(&set,nullptr);
}
const char *flag(bool value) { return value ? "true" : "false"; }
bool dns_ready() {
    esp_netif_t *station=esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
    esp_netif_dns_info_t dns={};
    return station && esp_netif_get_dns_info(station,ESP_NETIF_DNS_MAIN,&dns)==ESP_OK &&
        dns.ip.type==ESP_IPADDR_TYPE_V4 && dns.ip.u_addr.ip4.addr;
}
} // namespace

// -Wl,--wrap from platformio.ini: every policy change from the coordinator
// reaches the gate immediately. The real calls always run first.
extern "C" bool __real_ml_policy_apply(const cJSON *map);
extern "C" void __real_ml_policy_reset(void);
extern "C" void __real_ml_policy_suspend(void);
extern "C" bool __wrap_ml_policy_apply(const cJSON *map) {
    seed_clock(map);
    const bool applied=__real_ml_policy_apply(map);
    // Runs synchronously on ml_coord_task after registration + MapResponse; safe
    // to wipe the transient auth_key[] buffer without racing ml_coord_task.
    if(applied && !auth_key_wiped.exchange(true)) wipe_auth_key();
    gate.map_applied(applied,[] { return probe(false); });
    return applied;
}
extern "C" void __wrap_ml_policy_reset(void) { __real_ml_policy_reset(); gate.disarm(); }
extern "C" void __wrap_ml_policy_suspend(void) { __real_ml_policy_suspend(); gate.disarm(); }

// TCP/IP thread, every IPv4 packet on every netif: atomics only.
extern "C" int pocket_tailnet_ip4_input(struct pbuf *p,struct netif *inp) {
    uint8_t header[24];
    const bool tunnel=from_wg(inp);
    const u16_t copied=pbuf_copy_partial(p,header,sizeof(header),0);
    if(!tailnet::ipv4_drop(header,copied,p->tot_len,tunnel,gate.snapshot())) return 0;
    ++(tunnel ? drops_tunnel : drops_lan); pbuf_free(p); return 1;
}
// CONFIG_LWIP_HOOK_IP6_INPUT_CUSTOM: replaces IDF's default filter, keeping it.
extern "C" int lwip_hook_ip6_input(struct pbuf *p,struct netif *inp) {
    uint8_t destination[16]={};
    const bool copied=pbuf_copy_partial(p,destination,sizeof(destination),24)==sizeof(destination);
    const bool no_link_local=ip6_addr_isany(ip_2_ip6(&inp->ip6_addr[0]));
    if(copied && !tailnet::ipv6_drop(destination,from_wg(inp),no_link_local,gate.configured())) return 0;
    ++drops_ipv6; pbuf_free(p); return 1;
}

void tailnet_start() {
    uint32_t controller=0;
    if(!tailnet::parse_ipv4(WK_TAILNET_CONTROLLER_IP,controller) || !tailnet::controller_valid(controller)) return;
    probe_mutex=xSemaphoreCreateMutex(); configASSERT(probe_mutex);
    gate.configure(controller);
    ml_policy_set_control_loss(ML_POLICY_LOSS_STRICT,30); // loss blocks immediately
    bool stored_key=false, was_enrolled=false; nvs_handle_t handle;
    if(nvs_open(NVS_SPACE,NVS_READONLY,&handle)==ESP_OK) {
        size_t size=sizeof(auth_key); uint8_t value=0;
        stored_key=nvs_get_str(handle,"auth_key",auth_key,&size)==ESP_OK && auth_key[0];
        was_enrolled=nvs_get_u8(handle,"enrolled",&value)==ESP_OK && value==1;
        nvs_close(handle);
    }
    const tailnet::KeySource source=tailnet::auth_key_source(stored_key,was_enrolled,strlen(WK_TAILNET_AUTH_KEY)>0);
    if(source==tailnet::KeySource::COMPILED) strlcpy(auth_key,WK_TAILNET_AUTH_KEY,sizeof(auth_key));
    else if(source==tailnet::KeySource::NONE) memset(auth_key,0,sizeof(auth_key));
    enrolled=was_enrolled && source!=tailnet::KeySource::NVS;
    microlink_config_t config={};
    config.auth_key=auth_key; config.device_name=WK_TAILNET_HOSTNAME;
    config.enable_derp=true; config.enable_stun=true; config.enable_disco=true;
    config.max_peers=CONFIG_ML_MAX_PEERS; config.priority_peer_ip=controller;
    config.netcheck_override_enabled=true; config.netcheck_override_threshold_ms=20;
    // ctrl_host, exit_node_ip, advertise_routes and peer_api_port stay empty:
    // Tailscale SaaS with its built-in Noise key; no exit node, routes or PeerAPI.
    ml=microlink_init(&config);
    if(!ml) { wipe_auth_key(); start_stage=1; return; } // the gate never arms
    microlink_set_state_callback(ml,on_state,nullptr);
    start_stage=2;
    configASSERT(xTaskCreate(monitor,"tailnet",4096,nullptr,4,nullptr)==pdPASS);
}
bool tailnet_admit(int sockfd,uint32_t &binding) {
    binding=0;
    if(!gate.configured()) return true; // unconfigured image behaves as the LAN image
    uint32_t local=0, epoch=0;
    const tailnet::Route route=route_of(sockfd,&local);
    if(!gate.admit(route,local,[] { return probe(false); },epoch)) return false;
    binding=tailnet::bind(route,epoch); return true;
}
bool tailnet_maintenance_allowed(int sockfd) {
    return !gate.configured() || tailnet::maintenance_allowed(route_of(sockfd,nullptr));
}
bool tailnet_lost(uint32_t binding) { return tailnet::lost(binding,gate); }
bool tailnet_cleanup_needed(uint32_t binding,bool cleaned) { return tailnet::cleanup_needed(binding,cleaned,gate); }
uint32_t tailnet_epoch() { return gate.epoch(); }
void tailnet_status(char *out,size_t size) {
    const bool connected=ml && microlink_is_connected(ml);
    snprintf(out,size,"{\"configured\":%s,\"armed\":%s,\"connected\":%s,\"policy\":%s,\"clock\":%s,"
        "\"enrolled\":%s,\"epoch\":%lu,\"stage\":%u,\"start_error\":%ld,\"state\":%d,\"dns\":%s,\"dns_error\":%ld,"
        "\"drops\":{\"tunnel\":%lu,\"lan\":%lu,\"ipv6\":%lu}}",
        flag(gate.configured()),flag(gate.armed()),flag(connected),flag(ml && ml_policy_authority_active()),
        flag(time(nullptr)>=tailnet::CLOCK_FLOOR),flag(enrolled),(unsigned long)gate.epoch(),
        start_stage.load(),(long)start_error.load(),last_state.load(),flag(dns_ready()),(long)station_dns::last_error().load(),
        (unsigned long)drops_tunnel.load(),(unsigned long)drops_lan.load(),(unsigned long)drops_ipv6.load());
}
