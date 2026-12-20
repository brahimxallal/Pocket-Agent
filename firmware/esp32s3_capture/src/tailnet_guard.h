#pragma once
// Pure tailnet guard and authority state for the optional Tailscale profile.
// No ESP-IDF dependency: tests/wireless_tailnet.cpp exercises it natively.
// IPv4 addresses are host-order integers (a<<24|b<<16|c<<8|d).
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <cstring>

namespace tailnet {
constexpr uint16_t KVM_PORT=443;
constexpr int64_t CLOCK_FLOOR=1700000000; // ml_policy treats earlier time as unknown

inline uint16_t be16(const uint8_t *b) { return uint16_t((b[0]<<8)|b[1]); }
inline uint32_t be32(const uint8_t *b) { return (uint32_t(b[0])<<24)|(uint32_t(b[1])<<16)|(uint32_t(b[2])<<8)|b[3]; }
inline bool in_tailnet_range(uint32_t ip) { return (ip&0xffc00000u)==0x64400000u; } // 100.64.0.0/10
inline bool controller_valid(uint32_t ip) { return in_tailnet_range(ip); }
inline bool tailscale_ula(const uint8_t a[16]) { // fd7a:115c:a1e0::/48
    static const uint8_t prefix[6]={0xfd,0x7a,0x11,0x5c,0xa1,0xe0}; return !memcmp(a,prefix,6);
}
// Strict dotted quad: four decimal parts, no leading zeros, no spaces.
inline bool parse_ipv4(const char *text,uint32_t &out) {
    uint32_t value=0; unsigned parts=0;
    for(const char *c=text;;) {
        if(*c<'0' || *c>'9' || (c[0]=='0' && c[1]>='0' && c[1]<='9')) return false;
        unsigned part=0, digits=0;
        while(*c>='0' && *c<='9') { if(++digits>3) return false; part=part*10+unsigned(*c++-'0'); }
        if(part>255) return false;
        value=(value<<8)|part;
        if(++parts==4) { if(*c) return false; out=value; return true; }
        if(*c++!='.') return false;
    }
}

enum class Route : uint8_t { LAN, TAILNET, UNKNOWN };
// Classify an accepted HTTPS connection by its local address (getsockname).
// family 4: four address bytes; family 6: sixteen. Once the tailnet is
// configured, a 100.64.0.0/10 local address is the tunnel (the WireGuard netif
// claims that range); a Tailscale IPv6 address is unsupported and refused.
inline Route local_route(bool configured,int family,const uint8_t *addr,size_t length) {
    if(!configured) return Route::LAN;
    uint32_t v4;
    if(family==4 && length>=4) v4=be32(addr);
    else if(family==6 && length>=16) {
        static const uint8_t mapped[12]={0,0,0,0,0,0,0,0,0,0,0xff,0xff};
        if(memcmp(addr,mapped,12)) return tailscale_ula(addr) ? Route::UNKNOWN : Route::LAN;
        v4=be32(addr+12);
    } else return Route::UNKNOWN;
    return in_tailnet_range(v4) ? Route::TAILNET : Route::LAN;
}
inline bool maintenance_allowed(Route route) { return route==Route::LAN; } // OTA, debug: local only

struct Snapshot { bool configured, armed; uint32_t local, controller; };
// LWIP_HOOK_IP4_INPUT decision; true means drop. `h` holds the first `copied`
// bytes of the packet, `total` its pbuf length. On the WireGuard netif only an
// unfragmented, option-free TCP segment from the controller to local:443 passes,
// and only while armed. Elsewhere a tailnet destination is dropped (lwIP would
// otherwise accept it for the WireGuard netif's address: weak-host model).
inline bool ipv4_drop(const uint8_t *h,size_t copied,size_t total,bool from_wg,const Snapshot &s) {
    if(!from_wg) return s.configured && copied>=20 && in_tailnet_range(be32(h+16));
    if(!s.configured || !s.armed || !s.local || !s.controller || copied<24 || h[0]!=0x45) return true;
    const uint16_t length=be16(h+2);
    if(length<40 || length>total || (be16(h+6)&0xbfff) || h[9]!=6) return true;
    return be32(h+12)!=s.controller || be32(h+16)!=s.local || be16(h+22)!=KVM_PORT;
}
// IPv6 input: keep ESP-IDF's default no-link-local drop, refuse all IPv6 on the
// tunnel and any Tailscale IPv6 destination arriving elsewhere.
inline bool ipv6_drop(const uint8_t dst[16],bool from_wg,bool no_link_local,bool configured) {
    return from_wg || no_link_local || (configured && tailscale_ula(dst));
}
// Synthetic controller SYN to ask the real PacketFilter (ml_policy_rx) whether
// the controller is currently granted local:port. Never transmitted.
inline size_t make_probe_syn(uint8_t out[40],uint32_t src,uint32_t dst,uint16_t port) {
    memset(out,0,40);
    out[0]=0x45; out[3]=40; out[6]=0x40; out[8]=64; out[9]=6;
    for(unsigned i=0;i<4;++i) { out[12+i]=uint8_t(src>>(24-8*i)); out[16+i]=uint8_t(dst>>(24-8*i)); }
    out[20]=0xc0; out[22]=uint8_t(port>>8); out[23]=uint8_t(port); out[32]=0x50; out[33]=0x02; out[34]=0xff; out[35]=0xff;
    return 40;
}

struct Observation {
    bool configured=false, connected=false, fresh=false, permitted=false;
    uint32_t local=0, generation=0; // generation: Gate::generation() read before probing
};
// Authority gate. Only the monitor arms; any task may disarm.
// One 64-bit atomic word holds armed (bit 0), the authority epoch (bits 1-31)
// and a probe generation (bits 32-63), so every transition is a single CAS:
// - every disarm (a loss signal, armed or not) and every applied map advances
//   the generation, so an arm decided from an earlier probe cannot win
//   (2^32 events: 13 years at 10 per second);
// - armed->disarmed advances the epoch in the same step, and arming keeps it,
//   so each armed period has its own epoch and a session epoch that stopped
//   being valid never becomes valid again (2^31 losses).
// ESP32-S3 has no native 64-bit atomics: ESP-IDF implements them with a short
// spinlock critical section (no blocking, safe on the TCP/IP thread).
class Gate {
public:
    enum Change { NONE, ARMED, DISARMED };
    static constexpr uint32_t EPOCH_MASK=0x7fffffffu;
    void configure(uint32_t controller) {
        controller_=controller_valid(controller) ? controller : 0; configured_=controller_!=0;
    }
    bool configured() const { return configured_; }
    bool armed() const { return state_.load()&1u; }
    uint32_t generation() const { return gen_of(state_.load()); }
    uint32_t epoch() const { return epoch_of(state_.load()); }
    uint32_t local() const { return local_.load(); }
    uint32_t controller() const { return controller_.load(); }
    // Packet-path view. local_ changes only while disarmed, and every disarm
    // moves the epoch, so equal armed epochs around the read bind local_ to it.
    Snapshot snapshot() const {
        const uint64_t a=state_.load(); Snapshot s; s.configured=configured_; s.local=local_; s.controller=controller_;
        const uint64_t b=state_.load();
        s.armed=(a&1u) && (b&1u) && epoch_of(a)==epoch_of(b); return s;
    }
    // True only for the call that ended an armed period.
    bool disarm() {
        uint64_t s=state_.load();
        for(;;) {
            const bool was=s&1u;
            if(state_.compare_exchange_weak(s,pack(epoch_of(s)+(was?1u:0u),gen_of(s)+1u,false))) return was;
        }
    }
    Change observe(const Observation &o) {
        const bool want=configured_ && o.configured && o.connected && o.fresh && o.permitted && in_tailnet_range(o.local);
        const uint64_t s=state_.load();
        if(!want || ((s&1u) && o.local!=local_)) return disarm() ? DISARMED : NONE;
        if((s&1u) || gen_of(s)!=o.generation) return NONE;
        local_=o.local;
        uint64_t expected=s;
        return state_.compare_exchange_strong(expected,s|1u) ? ARMED : NONE;
    }
    // After every applied MapResponse, from the coordinator task: invalidate
    // probes taken before it, re-probe the new policy, disarm if it no longer
    // grants (or the map was rejected). Unchanged valid maps change nothing else.
    template<class Probe> bool map_applied(bool applied,Probe probe) {
        uint64_t s=state_.load();
        while(!state_.compare_exchange_weak(s,pack(epoch_of(s),gen_of(s)+1u,s&1u))) {}
        return (!applied || !probe()) && disarm();
    }
    bool session_valid(uint32_t session_epoch) const {
        const uint64_t s=state_.load(); return (s&1u) && epoch_of(s)==(session_epoch&EPOCH_MASK);
    }
    // Request-time admission: the live ml_policy_rx probe runs between two
    // reads of the state word; any loss or re-arm in between refuses.
    template<class Probe> bool admit(Route route,uint32_t request_local,Probe probe,uint32_t &epoch_out) {
        if(route==Route::LAN) return true;
        if(route!=Route::TAILNET) return false;
        const uint64_t s=state_.load();
        if(!(s&1u) || request_local!=local_) return false;
        if(!probe()) { disarm(); return false; }
        const uint64_t t=state_.load();
        if(!(t&1u) || epoch_of(t)!=epoch_of(s)) return false;
        epoch_out=epoch_of(s); return true;
    }
private:
    static uint64_t pack(uint32_t epoch,uint32_t gen,bool armed) {
        return (uint64_t(gen)<<32)|(uint64_t(epoch&EPOCH_MASK)<<1)|(armed?1u:0u);
    }
    static uint32_t gen_of(uint64_t s) { return uint32_t(s>>32); }
    static uint32_t epoch_of(uint64_t s) { return uint32_t(s>>1)&EPOCH_MASK; }
    std::atomic<uint64_t> state_{0};
    std::atomic<uint32_t> local_{0}, controller_{0};
    std::atomic<bool> configured_{false};
};
// Owner binding for the current session and the running sequence, stored by
// main.cpp in one atomic word each (0: LAN). Only admitted routes are bound.
// Lock-free readers (sequence stop, UART retry gate, admission) use lost();
// shared cancel/release/link_epoch cleanup happens only in safety_task under
// control_mutex after rechecking lost() for the SAME current session, so a
// tunnel event can never cancel a LAN session that replaced the owner.
constexpr uint32_t BOUND=0x80000000u;
inline bool lease_revokes(uint32_t binding,bool cleaned) { return !cleaned && (binding&BOUND); }
inline uint32_t bind(Route route,uint32_t epoch) { return route==Route::TAILNET ? BOUND|(epoch&Gate::EPOCH_MASK) : 0; }
inline bool same_route(uint32_t session_binding,uint32_t request_binding) { return (session_binding&BOUND)==(request_binding&BOUND); }
inline bool lost(uint32_t binding,const Gate &gate) { return (binding&BOUND) && !gate.session_valid(binding&Gate::EPOCH_MASK); }
// safety_task decision under control_mutex: clean up the current session once.
inline bool cleanup_needed(uint32_t session_binding,bool cleaned,const Gate &gate) {
    return !cleaned && lost(session_binding,gate);
}

// RFC 3339 UTC ("Z") as sent in MapResponse.ControlTime; 1970-2099 only.
inline bool parse_utc(const char *s,int64_t &out) {
    if(!s || strlen(s)<20) return false;
    const char *shape="dddd-dd-ddTdd:dd:dd";
    for(unsigned i=0;i<19;++i) if(shape[i]=='d' ? s[i]<'0' || s[i]>'9' : s[i]!=shape[i]) return false;
    const char *rest=s+19;
    if(*rest=='.') { const char *digits=++rest; while(*rest>='0' && *rest<='9') ++rest; if(rest==digits) return false; }
    if(rest[0]!='Z' || rest[1]) return false;
    auto n=[s](unsigned at,unsigned width) { int v=0; for(unsigned i=0;i<width;++i) v=v*10+(s[at+i]-'0'); return v; };
    const int y=n(0,4), m=n(5,2), d=n(8,2), hh=n(11,2), mm=n(14,2), ss=n(17,2);
    static const int days[]={31,28,31,30,31,30,31,31,30,31,30,31};
    const bool leap=y%4==0 && (y%100!=0 || y%400==0);
    if(y<1970 || y>2099 || m<1 || m>12 || d<1 || d>days[m-1]+(m==2 && leap) || hh>23 || mm>59 || ss>59) return false;
    // Days from civil (Howard Hinnant), valid for the proleptic Gregorian calendar.
    const int yy=y-(m<=2), era=yy/400, yoe=yy-era*400, mp=(m+9)%12;
    const int doy=(153*mp+2)/5+d-1, doe=yoe*365+yoe/4-yoe/100+doy;
    const int64_t day=int64_t(era)*146097+doe-719468;
    out=day*86400+hh*3600+mm*60+ss; return true;
}
inline bool should_set_clock(int64_t now,int64_t control) {
    return control>=CLOCK_FLOOR && (now<CLOCK_FLOOR || now-control>30 || control-now>30);
}

enum class KeySource : uint8_t { NVS, COMPILED, NONE };
// Transient NVS key first; a compiled key only before enrollment; afterwards the
// persisted MicroLink identity re-registers without sending any key.
inline KeySource auth_key_source(bool nvs_present,bool enrolled,bool compiled_present) {
    if(nvs_present) return KeySource::NVS;
    return !enrolled && compiled_present ? KeySource::COMPILED : KeySource::NONE;
}
} // namespace tailnet
