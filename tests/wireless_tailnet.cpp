// Tailnet guard and authority lifecycle with synthetic packets and fake events only.
#include "tailnet_guard.h"
#include <atomic>
#include <cstring>
#include <iostream>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>
#define CHECK(expr) do { if(!(expr)) throw std::runtime_error(#expr); } while(false)

using tailnet::Gate;
using tailnet::Observation;
using tailnet::Route;
using tailnet::Snapshot;

static uint32_t ip(unsigned a,unsigned b,unsigned c,unsigned d) { return (a<<24)|(b<<16)|(c<<8)|d; }
static const uint32_t LOCAL=ip(100,101,2,3), CONTROLLER=ip(100,88,7,9), OTHER=ip(100,77,1,1);
static const uint32_t LAN_IP=ip(192,168,1,50);

static void put32(uint8_t *b,uint32_t v) { b[0]=uint8_t(v>>24); b[1]=uint8_t(v>>16); b[2]=uint8_t(v>>8); b[3]=uint8_t(v); }
static void put16(uint8_t *b,uint16_t v) { b[0]=uint8_t(v>>8); b[1]=uint8_t(v); }
struct Packet { uint8_t b[64]; size_t total; };
static Packet tcp(uint32_t src,uint32_t dst,uint16_t port) {
    Packet p={}; p.total=40;
    p.b[0]=0x45; put16(p.b+2,40); put16(p.b+6,0x4000); p.b[8]=64; p.b[9]=6;
    put32(p.b+12,src); put32(p.b+16,dst); put16(p.b+20,51000); put16(p.b+22,port); p.b[32]=0x50; p.b[33]=0x02;
    return p;
}
static Observation ok(const Gate &g) { Observation o; o.configured=true; o.connected=true; o.fresh=true;
    o.local=LOCAL; o.permitted=true; o.generation=g.generation(); return o; }
static bool yes() { return true; }
static bool no() { return false; }
static void arm(Gate &g) { g.configure(CONTROLLER); CHECK(g.observe(ok(g))==Gate::ARMED); }
static bool drop(const Packet &p,bool wg,const Gate &g,size_t copied=40) {
    return tailnet::ipv4_drop(p.b,copied,p.total,wg,g.snapshot());
}

static void unconfigured() {
    Gate g; Observation o=ok(g); o.configured=false;
    CHECK(g.observe(o)==Gate::NONE && !g.armed());
    g.configure(0); CHECK(!g.configured() && g.observe(ok(g))==Gate::NONE && !g.armed());
    CHECK(drop(tcp(CONTROLLER,LOCAL,443),true,g));        // tunnel input never passes
    CHECK(!drop(tcp(ip(10,0,0,2),LOCAL,443),false,g));    // LAN untouched while unconfigured
    const uint8_t mapped[16]={0,0,0,0,0,0,0,0,0,0,0xff,0xff,100,101,2,3};
    CHECK(tailnet::local_route(false,6,mapped,16)==Route::LAN);
    uint32_t parsed=1; CHECK(!tailnet::parse_ipv4("",parsed));
    CHECK(!tailnet::controller_valid(LAN_IP) && tailnet::controller_valid(CONTROLLER));
}
static void valid() {
    Gate g; arm(g);
    CHECK(g.armed() && g.local()==LOCAL && !drop(tcp(CONTROLLER,LOCAL,443),true,g));
    Packet ack=tcp(CONTROLLER,LOCAL,443); ack.b[33]=0x10; put16(ack.b+6,0); CHECK(!drop(ack,true,g)); // DF optional
    uint32_t v=0; CHECK(tailnet::parse_ipv4("100.88.7.9",v) && v==CONTROLLER);
    const char *bad[]={"100.88.7","100.88.7.9.1","100.88.7.256","100.088.7.9"," 100.88.7.9","100.88.7.9 ","1e2.1.1.1"};
    for(const char *text:bad) CHECK(!tailnet::parse_ipv4(text,v));
}
static void invalid_packets() {
    Gate g; arm(g);
    CHECK(drop(tcp(OTHER,LOCAL,443),true,g));            // wrong tailnet sender
    CHECK(drop(tcp(CONTROLLER,OTHER,443),true,g));       // wrong destination
    CHECK(drop(tcp(CONTROLLER,LOCAL,80),true,g));        // setup page / other services
    CHECK(drop(tcp(CONTROLLER,LOCAL,8443),true,g));
    Packet udp=tcp(CONTROLLER,LOCAL,443); udp.b[9]=17; CHECK(drop(udp,true,g));
    Packet icmp=tcp(CONTROLLER,LOCAL,443); icmp.b[9]=1; CHECK(drop(icmp,true,g));
    Packet options=tcp(CONTROLLER,LOCAL,443); options.b[0]=0x46; CHECK(drop(options,true,g));
    Packet v6=tcp(CONTROLLER,LOCAL,443); v6.b[0]=0x60; CHECK(drop(v6,true,g));
    Packet more=tcp(CONTROLLER,LOCAL,443); put16(more.b+6,0x2000); CHECK(drop(more,true,g));   // MF
    Packet later=tcp(CONTROLLER,LOCAL,443); put16(later.b+6,0x0001); CHECK(drop(later,true,g)); // offset
    Packet reserved=tcp(CONTROLLER,LOCAL,443); put16(reserved.b+6,0x8000); CHECK(drop(reserved,true,g));
    Packet longer=tcp(CONTROLLER,LOCAL,443); put16(longer.b+2,41); CHECK(drop(longer,true,g)); // claims > pbuf
    Packet tiny=tcp(CONTROLLER,LOCAL,443); put16(tiny.b+2,39); CHECK(drop(tiny,true,g));
    CHECK(drop(tcp(CONTROLLER,LOCAL,443),true,g,23));    // truncated copy
    Gate idle; idle.configure(CONTROLLER); CHECK(drop(tcp(CONTROLLER,LOCAL,443),true,idle)); // not armed
}
static void spoofing() {
    Gate g; arm(g);
    CHECK(drop(tcp(CONTROLLER,LOCAL,443),false,g));           // tailnet address arriving on Wi-Fi
    CHECK(drop(tcp(ip(192,168,1,9),LOCAL,443),false,g));
    CHECK(drop(tcp(CONTROLLER,ip(100,64,0,1),443),false,g));  // MicroLink's temporary address
    CHECK(!drop(tcp(CONTROLLER,LAN_IP,443),false,g));         // spoofed source to LAN IP stays LAN
    CHECK(!drop(tcp(ip(192,168,1,9),LAN_IP,443),false,g));
    Gate disarmed; disarmed.configure(CONTROLLER);
    CHECK(drop(tcp(CONTROLLER,LOCAL,443),false,disarmed));     // configured, tunnel down: still dropped
    const uint8_t ula[16]={0xfd,0x7a,0x11,0x5c,0xa1,0xe0,0,0,0,0,0,0,0,0,0,1};
    const uint8_t lan6[16]={0xfe,0x80,0,0,0,0,0,0,0,0,0,0,0,0,0,1};
    CHECK(tailnet::ipv6_drop(ula,false,false,true) && tailnet::ipv6_drop(lan6,true,false,true));
    CHECK(!tailnet::ipv6_drop(lan6,false,false,true) && tailnet::ipv6_drop(lan6,false,true,true));
    CHECK(!tailnet::ipv6_drop(ula,false,false,false));
}
static void routes() {
    const uint8_t v4[4]={100,101,2,3}, old[4]={100,99,9,9}, lan[4]={192,168,1,50};
    const uint8_t mapped[16]={0,0,0,0,0,0,0,0,0,0,0xff,0xff,100,101,2,3};
    const uint8_t mapped_lan[16]={0,0,0,0,0,0,0,0,0,0,0xff,0xff,192,168,1,50};
    const uint8_t ula[16]={0xfd,0x7a,0x11,0x5c,0xa1,0xe0,0,0,0,0,0,0,0,0,0,1};
    const uint8_t lan6[16]={0xfe,0x80,0,0,0,0,0,0,0,0,0,0,0,0,0,1};
    CHECK(tailnet::local_route(true,4,v4,4)==Route::TAILNET && tailnet::local_route(true,4,old,4)==Route::TAILNET);
    CHECK(tailnet::local_route(true,4,lan,4)==Route::LAN && tailnet::local_route(true,6,mapped,16)==Route::TAILNET);
    CHECK(tailnet::local_route(true,6,mapped_lan,16)==Route::LAN && tailnet::local_route(true,6,ula,16)==Route::UNKNOWN);
    CHECK(tailnet::local_route(true,6,lan6,16)==Route::LAN && tailnet::local_route(true,0,v4,4)==Route::UNKNOWN);
    CHECK(tailnet::local_route(true,4,v4,3)==Route::UNKNOWN);
    CHECK(tailnet::maintenance_allowed(Route::LAN) && !tailnet::maintenance_allowed(Route::TAILNET));
    CHECK(!tailnet::maintenance_allowed(Route::UNKNOWN));
}
static void admission() {
    Gate g; arm(g); uint32_t epoch=99;
    CHECK(g.admit(Route::LAN,LAN_IP,no,epoch) && epoch==99);     // LAN never asks the tunnel
    CHECK(!g.admit(Route::UNKNOWN,LOCAL,yes,epoch));
    CHECK(g.admit(Route::TAILNET,LOCAL,yes,epoch) && epoch==g.epoch());
    CHECK(!g.admit(Route::TAILNET,ip(100,99,9,9),yes,epoch));   // connection to an old tailnet address
    CHECK(g.armed());
    const uint32_t before=g.epoch();
    CHECK(!g.admit(Route::TAILNET,LOCAL,no,epoch));              // live policy no longer grants
    CHECK(!g.armed() && g.epoch()==before+1);
    CHECK(!g.admit(Route::TAILNET,LOCAL,yes,epoch));             // disarmed until the monitor re-arms
    // The probe runs between two state reads: a loss and re-arm during the probe is refused.
    Gate raced; arm(raced); uint32_t got=0;
    CHECK(!raced.admit(Route::TAILNET,LOCAL,[&] { raced.disarm(); return raced.observe(ok(raced))==Gate::ARMED; },got));
    CHECK(raced.armed() && got==0);
}
static void revoked_policy() {
    Gate g; arm(g); const uint32_t session=g.epoch(); CHECK(g.session_valid(session));
    Observation o=ok(g); o.permitted=false;
    CHECK(g.observe(o)==Gate::DISARMED && !g.session_valid(session) && g.epoch()==session+1);
    CHECK(g.observe(o)==Gate::NONE && g.epoch()==session+1);
    const char *losses[]={"connected","fresh","local","configured","range"};
    for(const char *loss:losses) {
        Gate h; arm(h); Observation lost=ok(h);
        if(!strcmp(loss,"connected")) lost.connected=false;
        if(!strcmp(loss,"fresh")) lost.fresh=false;
        if(!strcmp(loss,"local")) lost.local=0;
        if(!strcmp(loss,"configured")) lost.configured=false;
        if(!strcmp(loss,"range")) lost.local=LAN_IP;
        CHECK(h.observe(lost)==Gate::DISARMED && !h.armed());
    }
    Gate moved; arm(moved); Observation renumbered=ok(moved); renumbered.local=ip(100,99,9,9);
    CHECK(moved.observe(renumbered)==Gate::DISARMED);             // address change revokes first
    renumbered.generation=moved.generation();
    CHECK(moved.observe(renumbered)==Gate::ARMED && moved.local()==ip(100,99,9,9));
}
static void map_updates() {
    Gate g; arm(g); const uint32_t session=g.epoch();
    for(int i=0;i<5;++i) CHECK(!g.map_applied(true,yes));       // unchanged valid maps
    CHECK(g.armed() && g.session_valid(session));
    CHECK(g.map_applied(true,no) && !g.session_valid(session));   // grant removed
    Gate rejected; arm(rejected); CHECK(rejected.map_applied(false,yes) && !rejected.armed());
    Gate idle; idle.configure(CONTROLLER); CHECK(!idle.map_applied(false,no));
    // A probe taken before a revoking map must not arm after it.
    Gate stale; stale.configure(CONTROLLER); Observation before=ok(stale);
    stale.map_applied(true,no);
    CHECK(stale.observe(before)==Gate::NONE && !stale.armed());
    before.generation=stale.generation(); CHECK(stale.observe(before)==Gate::ARMED);
    // A valid map also invalidates a probe taken before it; the next probe arms.
    Gate valid; valid.configure(CONTROLLER); Observation early=ok(valid);
    CHECK(!valid.map_applied(true,yes) && valid.observe(early)==Gate::NONE);
    CHECK(valid.observe(ok(valid))==Gate::ARMED);
    // Arming that wins the race before the map is undone by the post-map probe.
    Gate raced; raced.configure(CONTROLLER); Observation first=ok(raced);
    CHECK(raced.observe(first)==Gate::ARMED && raced.map_applied(true,no) && !raced.armed());
}
static void stale_probe() {
    // Probe taken while armed, then tunnel loss: that probe must not re-arm.
    Gate g; arm(g); Observation before=ok(g);
    CHECK(g.disarm() && g.observe(before)==Gate::NONE && !g.armed());
    CHECK(g.observe(ok(g))==Gate::ARMED);
    // Probe taken while disarmed, then a loss signal (already disarmed): must not arm.
    Gate idle; idle.configure(CONTROLLER); Observation early=ok(idle);
    CHECK(!idle.disarm() && idle.observe(early)==Gate::NONE && !idle.armed());
    CHECK(idle.observe(ok(idle))==Gate::ARMED);
    // A loss reported between the monitor's own disarm and its next probe also counts.
    Gate moved; arm(moved); Observation lost=ok(moved); lost.connected=false;
    CHECK(moved.observe(lost)==Gate::DISARMED); Observation later=ok(moved);
    moved.disarm(); CHECK(moved.observe(later)==Gate::NONE);
}
static void generation_wrap() {
    // An observation saved before many loss/map events must never become current
    // again: the generation does not cycle within any realistic service life.
    const unsigned counts[]={255,256,257,65536,65537};
    for(unsigned count:counts) {
        Gate g; g.configure(CONTROLLER); const Observation saved=ok(g);
        for(unsigned i=0;i<count;++i) g.disarm();
        CHECK(g.observe(saved)==Gate::NONE && !g.armed());
        Gate m; m.configure(CONTROLLER); const Observation before=ok(m);
        for(unsigned i=0;i<count;++i) m.map_applied(true,yes);
        CHECK(m.observe(before)==Gate::NONE && !m.armed());
        CHECK(m.observe(ok(m))==Gate::ARMED);
    }
    Gate e; arm(e); uint32_t first=e.epoch();
    for(unsigned i=0;i<70000;++i) { CHECK(e.disarm()); CHECK(e.observe(ok(e))==Gate::ARMED); }
    CHECK(e.epoch()==first+70000 && !e.session_valid(first));
}
static void epoch_linearized() {
    // armed and epoch change in one atomic transition: once a session epoch
    // stops being valid it can never become valid again, even while other
    // threads disarm and re-arm concurrently.
    for(int round=0;round<20;++round) {
        Gate g; arm(g); const uint32_t session=g.epoch();
        std::atomic<bool> stop(false), violation(false);
        std::thread reader([&] {
            bool lost=false;
            while(!stop) { const bool valid=g.session_valid(session); if(!valid) lost=true; else if(lost) violation=true; }
        });
        std::thread disarmer([&] { for(int i=0;i<2000;++i) g.disarm(); });
        std::thread monitor([&] { for(int i=0;i<2000;++i) g.observe(ok(g)); });
        disarmer.join(); monitor.join(); stop=true; reader.join();
        CHECK(!violation);
        Snapshot s=g.snapshot(); CHECK(!s.armed || s.local==LOCAL);
    }
}
static void reconnect() {
    Gate g; arm(g); const uint32_t first=g.epoch();
    Observation down=ok(g); down.connected=false; CHECK(g.observe(down)==Gate::DISARMED);
    CHECK(g.observe(ok(g))==Gate::ARMED);
    CHECK(!g.session_valid(first));                    // reconnect restores no session authority
    uint32_t fresh=0; CHECK(g.admit(Route::TAILNET,LOCAL,yes,fresh) && fresh==first+1 && g.session_valid(fresh));
}
// Model of main.cpp's control_mutex-protected owner state. Bindings are what
// main.cpp stores; cleanup() is the safety_task decision taken under the mutex.
struct Control {
    uint32_t session=0, player=0, link_epoch=10, releases=0; bool control_ok=false, running=false, cleaned=false;
    void connect(Gate &g,Route r) {           // connect_handler: replaces owner, cancels old sequence
        uint32_t e=0; CHECK(g.admit(r,r==Route::LAN ? LAN_IP : LOCAL,yes,e));
        running=false; session=tailnet::bind(r,e); control_ok=true; cleaned=false;
    }
    void play() { player=session; running=true; }
    bool active(const Gate &g) const { return control_ok && !tailnet::lost(session,g); }
    void cleanup(const Gate &g) {             // safety_task, under control_mutex, same-session recheck
        if(!tailnet::cleanup_needed(session,cleaned,g)) return;
        cleaned=true; ++link_epoch; control_ok=false; if(running) running=false; ++releases;
    }
};
static void playback_loss() {
    Gate g; arm(g); Control c; c.connect(g,Route::TAILNET); c.play();
    CHECK(c.active(g) && !tailnet::lost(c.player,g));
    CHECK(g.disarm());                                     // tunnel loss published atomically
    CHECK(tailnet::lost(c.player,g) && !c.active(g));      // player stop and admission see it at once
    c.cleanup(g); CHECK(!c.running && c.releases==1 && c.link_epoch==11);
    CHECK(g.observe(ok(g))==Gate::ARMED && g.disarm());
    c.cleanup(g); CHECK(c.releases==1 && c.link_epoch==11); // cleaned once; the session stays dead
    CHECK(g.observe(ok(g))==Gate::ARMED && !c.active(g));   // re-arm does not revive it
    CHECK(tailnet::bind(Route::LAN,123)==0 && tailnet::bind(Route::UNKNOWN,5)==0);
    CHECK(tailnet::same_route(0,0));
    CHECK(tailnet::same_route(tailnet::bind(Route::TAILNET,1),tailnet::bind(Route::TAILNET,2)));
    CHECK(!tailnet::same_route(0,tailnet::bind(Route::TAILNET,1)));
    CHECK(!tailnet::same_route(tailnet::bind(Route::TAILNET,1),0));
}
static void local_unaffected() {
    Gate g; arm(g); Control c; c.connect(g,Route::LAN); c.play();
    CHECK(g.disarm()); c.cleanup(g);
    CHECK(c.active(g) && c.running && c.releases==0 && c.link_epoch==10 && !tailnet::lost(c.player,g));
    uint32_t e=0; CHECK(g.admit(Route::LAN,LAN_IP,no,e) && tailnet::maintenance_allowed(Route::LAN));
    CHECK(!drop(tcp(ip(192,168,1,9),LAN_IP,443),false,g));
}
static void owner_interleaving() {
    // Tunnel loss, then a LAN connect replaces the owner before cleanup runs:
    // the old tunnel event must not cancel or release the new LAN session.
    Gate g; arm(g); Control c; c.connect(g,Route::TAILNET); c.play();
    CHECK(g.disarm());
    c.connect(g,Route::LAN); c.play();
    c.cleanup(g);
    CHECK(c.active(g) && c.running && c.releases==0 && c.link_epoch==10);
    // Loss, re-arm and a new tailnet connect before cleanup: the new session is untouched.
    Gate h; arm(h); Control d; d.connect(h,Route::TAILNET);
    CHECK(h.disarm() && h.observe(ok(h))==Gate::ARMED);
    d.connect(h,Route::TAILNET); d.play(); d.cleanup(h);
    CHECK(d.active(h) && d.running && d.releases==0);
    // The old session's packed binding stays lost forever after its epoch moved.
    Gate k; arm(k); const uint32_t old=tailnet::bind(Route::TAILNET,k.epoch());
    CHECK(k.disarm() && k.observe(ok(k))==Gate::ARMED && tailnet::lost(old,k));
}
static void no_replay() {
    // After loss a stale session cannot act; only a fresh connect epoch is valid, never the old one.
    Gate g; arm(g); uint32_t session=0; CHECK(g.admit(Route::TAILNET,LOCAL,yes,session));
    g.disarm(); g.observe(ok(g));
    for(int retry=0;retry<3;++retry) CHECK(!g.session_valid(session));
    uint32_t next=0; CHECK(g.admit(Route::TAILNET,LOCAL,yes,next) && next!=session);
}
static void probe_packet() {
    uint8_t syn[40]; CHECK(tailnet::make_probe_syn(syn,CONTROLLER,LOCAL,443)==40);
    CHECK(syn[0]==0x45 && syn[9]==6 && tailnet::be32(syn+12)==CONTROLLER && tailnet::be32(syn+16)==LOCAL);
    CHECK(tailnet::be16(syn+2)==40 && tailnet::be16(syn+22)==443 && syn[32]==0x50 && syn[33]==0x02);
    Gate g; arm(g); CHECK(!tailnet::ipv4_drop(syn,40,40,true,g.snapshot()));
}
static void clock_and_keys() {
    int64_t t=0;
    CHECK(tailnet::parse_utc("2026-11-15T12:34:56Z",t) && t==1794746096);
    CHECK(tailnet::parse_utc("2026-11-15T12:34:56.123456789Z",t) && t==1794746096);
    CHECK(tailnet::parse_utc("2028-02-29T00:00:00Z",t) && t==1835395200);
    const char *bad[]={"2027-02-29T00:00:00Z","2026-11-15T12:34:56+01:00","2026-11-15 12:34:56Z","2026-13-01T00:00:00Z",
        "2026-11-15T24:00:00Z","2026-11-15T12:34:56.Z","1969-12-31T23:59:59Z","2100-01-01T00:00:00Z","0001-01-01T00:00:00Z",""};
    for(const char *text:bad) CHECK(!tailnet::parse_utc(text,t));
    CHECK(tailnet::should_set_clock(0,1794746096) && tailnet::should_set_clock(1794746096+31,1794746096));
    CHECK(!tailnet::should_set_clock(1794746096+30,1794746096) && !tailnet::should_set_clock(1794746096,1600000000));
    using tailnet::KeySource;
    CHECK(tailnet::auth_key_source(true,true,true)==KeySource::NVS);
    CHECK(tailnet::auth_key_source(false,false,true)==KeySource::COMPILED);
    CHECK(tailnet::auth_key_source(false,true,true)==KeySource::NONE);  // enrolled identity reconnects keyless
    CHECK(tailnet::auth_key_source(false,false,false)==KeySource::NONE);
}

int main(int argc,char **argv) {
    try {
        CHECK(argc==2); const std::string test=argv[1];
        if(test=="unconfigured") unconfigured();
        else if(test=="valid") valid();
        else if(test=="invalid_packets") invalid_packets();
        else if(test=="spoofing") spoofing();
        else if(test=="routes") routes();
        else if(test=="admission") admission();
        else if(test=="revoked_policy") revoked_policy();
        else if(test=="map_updates") map_updates();
        else if(test=="reconnect") reconnect();
        else if(test=="playback_loss") playback_loss();
        else if(test=="local_unaffected") local_unaffected();
        else if(test=="owner_interleaving") owner_interleaving();
        else if(test=="stale_probe") stale_probe();
        else if(test=="epoch_linearized") epoch_linearized();
        else if(test=="generation_wrap") generation_wrap();
        else if(test=="no_replay") no_replay();
        else if(test=="probe_packet") probe_packet();
        else if(test=="clock_and_keys") clock_and_keys();
        else throw std::runtime_error("unknown tailnet test");
        return 0;
    } catch(const std::exception &e) { std::cerr << e.what() << '\n'; return 1; }
}
