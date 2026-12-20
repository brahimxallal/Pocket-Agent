#include "sequence.h"
#include "wireless_wire.h"
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>
#include <algorithm>
#include <cassert>
#include <stdexcept>

// Avoid the Windows CRT abort dialog: failures must be ordinary process exits.
#undef assert
#define assert(expr) do { if(!(expr)) throw std::runtime_error(#expr); } while(false)

static std::vector<uint8_t> body(unsigned count=3,unsigned delay=12) {
    std::vector<uint8_t> b(sequence::HEADER+count*sequence::STEP+sequence::TRAILER,0);
    memcpy(b.data(),"PKS1",4); wireless::put(b.data()+20,7); wireless::put16(b.data()+24,uint16_t(count));
    for(unsigned i=0;i<count;++i) {
        uint8_t *s=b.data()+sequence::HEADER+i*sequence::STEP;
        s[0]=wireless::REPORT; wireless::put16(s+2,uint16_t(delay)); s[6]=uint8_t(4+i);
    }
    wireless::put(b.data()+b.size()-4,wireless::crc(b.data(),b.size()-4)); return b;
}
struct Fake {
    int64_t time=0, cancel_at=-1; unsigned sent=0, releases=0, fail_at=0;
    bool release_ok=true; const char *stop=""; int64_t lease_at=-1;
    std::vector<int64_t> times; std::vector<uint32_t> sleeps;
    static uint8_t send(void *p,uint8_t op,const uint8_t *report) {
        Fake &f=*static_cast<Fake*>(p); assert(op==wireless::REPORT && report[2]==4+f.sent);
        f.times.push_back(f.time); ++f.sent; f.time+=2000;
        return f.sent==f.fail_at ? 255 : wireless::OK;
    }
    static int64_t now(void *p) { return static_cast<Fake*>(p)->time; }
    static void sleep(void *p,uint32_t us) {
        Fake &f=*static_cast<Fake*>(p); assert(us && us<=10000); f.sleeps.push_back(us); f.time+=us;
    }
    static const char *reason(void *p) {
        Fake &f=*static_cast<Fake*>(p);
        if(f.lease_at>=0 && sequence::lease_expired(f.time,f.lease_at)) return "lease";
        return f.cancel_at>=0 && f.time>=f.cancel_at ? "cancelled" : f.stop;
    }
    static bool release(void *p) { Fake &f=*static_cast<Fake*>(p); ++f.releases; return f.release_ok; }
    sequence::Hooks hooks() { return {this,send,now,sleep,reason,release}; }
};
static void run(sequence::Player &p,Fake &f) {
    unsigned guard=0;
    while(p.running()) { assert(++guard<100); p.tick(f.hooks()); if(p.running()) sequence::wait_until(f.hooks(),p.wake_us); }
}
static int player(const std::string &name) {
    auto b=body(); Fake f; sequence::Player p;
    assert(!strcmp(p.accept(b.data(),b.size(),6,0),"accepted"));
    if(name=="player_done") {
        run(p,f); assert(!strcmp(p.result.state,"done") && p.result.completed==3 && p.result.count==3);
        assert(p.result.released==-1 && p.result.uart_status==0 && !f.releases);
        assert((f.times==std::vector<int64_t>{0,14000,28000}));
        assert((f.sleeps==std::vector<uint32_t>{10000,2000,10000,2000,10000,2000}));
        assert(p.result.elapsed_ms==42);
    } else if(name=="player_failed" || name=="player_release_failed") {
        f.fail_at=2; f.release_ok=name!="player_release_failed"; run(p,f);
        assert(!strcmp(p.result.state,"failed") && p.result.completed==1 && f.sent==2);
        assert(p.result.uart_status==255 && p.result.released==int(f.release_ok) && f.releases==1);
    } else if(name=="player_cancel") {
        f.cancel_at=7000; run(p,f); assert(f.sent==1 && f.releases==1);
        assert(!strcmp(p.result.state,"cancelled") && p.result.completed==1 && f.time==12000);
    } else if(name=="player_gates") {
        for(const char *reason:{"inactive","link_epoch","kill_switch","update_mode","cancelled"}) {
            sequence::Player q; Fake g; g.stop=reason; q.accept(b.data(),b.size(),6,0); run(q,g);
            assert(g.sent==0 && g.releases==1 && !strcmp(q.result.reason,reason));
        }
        p.tick(f.hooks()); f.stop="link_epoch"; run(p,f); assert(f.sent==1 && f.releases==1);
    } else if(name=="player_identity") {
        assert(!strcmp(p.accept(b.data(),b.size(),7,0),"duplicate"));
        auto other=b; other[38]=0; wireless::put(other.data()+other.size()-4,wireless::crc(other.data(),other.size()-4));
        assert(!strcmp(p.accept(other.data(),other.size(),7,0),"busy"));
        run(p,f); assert(!strcmp(p.accept(b.data(),b.size(),7,f.time),"duplicate") && f.sent==3);
        assert(!strcmp(p.accept(other.data(),other.size(),7,f.time),"sequence"));
        wireless::put(other.data()+20,9); assert(!strcmp(p.accept(other.data(),other.size(),7,f.time),"sequence"));
        p.forget(); assert(!p.present && !strcmp(p.accept(b.data(),b.size(),7,f.time),"sequence"));
        wireless::put(b.data()+20,8); assert(!strcmp(p.accept(b.data(),b.size(),7,f.time),"accepted"));
    } else if(name=="player_lease") {
        assert(!sequence::lease_expired(2499999,0));
        assert(sequence::lease_expired(2500000,0));
        assert(!sequence::lease_expired(4000000,2000000));
        assert(sequence::lease_expired(4500000,2000000));
        assert(!sequence::lease_expired(100,200));
        b=body(10,1000); p.forget(); p.accept(b.data(),b.size(),6,0); f.lease_at=0;
        run(p,f); assert(!strcmp(p.result.state,"cancelled") && !strcmp(p.result.reason,"lease"));
        assert(f.sent==3 && f.releases==1 && p.result.released==1 && f.time<2510000);
    } else if(name=="player_zero_delay") {
        b=body(3,0); p.forget(); p.accept(b.data(),b.size(),6,0); run(p,f);
        assert(f.sleeps.empty() && p.result.completed==3 && p.result.elapsed_ms==6);
    } else return 1;
    return 0;
}
static int uart(const std::string &name) {
    wireless::Packet request={}; request.op=wireless::REPORT; request.session=12; request.seq=41; request.data[2]=4;
    sequence::UartExchange x(request,1000000);
    uint8_t original[wireless::SIZE]; memcpy(original,x.bytes,sizeof(original));
    wireless::Packet ack=request; ack.op|=0x80; memset(ack.data,0,sizeof(ack.data));
    if(name=="uart_retry") {
        assert(x.remaining(1000000)==60000 && x.poll(1059999)==sequence::WAIT);
        assert(x.poll(1060000)==sequence::RETRY && x.remaining(1060000)==190000);
        assert(!memcmp(original,x.bytes,sizeof(original)) && x.request.seq==41);
        assert(x.poll(1060000)==sequence::WAIT && x.poll(1249999)==sequence::WAIT);
        assert(x.poll(1250000)==sequence::EXPIRED && !x.receive(ack,1250000));
    } else if(name=="uart_ack") {
        auto stale=ack; --stale.seq; assert(!x.receive(stale,1010000));
        stale=ack; ++stale.session; assert(!x.receive(stale,1020000));
        stale=ack; stale.op=wireless::RELEASE|0x80; assert(!x.receive(stale,1030000));
        assert(x.poll(1060000)==sequence::RETRY);
        assert(x.receive(ack,1060001) && x.poll(1240000)==sequence::COMPLETE);
        assert(x.ack.data[0]==wireless::OK && !memcmp(original,x.bytes,sizeof(original)));
    } else if(name=="uart_negative_ack") {
        ack.data[0]=wireless::USB_FAILED;
        assert(x.receive(ack,1001000) && x.poll(1060000)==sequence::COMPLETE);
        assert(x.ack.data[0]==wireless::USB_FAILED);
    } else if(name=="uart_stop_guard") {
        for(uint8_t op:{wireless::REPORT,wireless::ABSOLUTE,wireless::OPEN,wireless::RELEASE}) {
            const bool cleanup=op==wireless::OPEN || op==wireless::RELEASE;
            assert(sequence::input_retry_allowed(op,false,false,7,7,true,false,false));
            for(unsigned gate=0;gate<6;++gate) {
                assert(sequence::input_retry_allowed(op,gate==0,gate==1,7,gate==2?8:7,
                    gate!=3,gate==4,gate==5)==cleanup);
            }
        }
    } else if(name=="uart_probe") {
        sequence::UartExchange probe(request,0,40000,0);
        assert(probe.remaining(0)==40000 && probe.poll(39999)==sequence::WAIT);
        assert(probe.poll(40000)==sequence::EXPIRED);
    } else return 1;
    return 0;
}
static int frames() {
    wireless::FrameHistory h;
    assert(!h.count && !h.interval_ms());
    h.push(100,42,100000); assert(h.count==1 && h.recent().id==1 && h.recent().stable==1);
    h.push(100,42,133000); assert(h.recent().stable==2 && h.interval_ms()==33);
    h.push(101,42,166000); assert(h.recent().stable==1);
    h.push(101,43,199000); assert(h.recent().stable==1);
    for(unsigned i=0;i<10;++i) h.push(101,43,232000+33000*i);
    assert(h.count==8 && h.recent().id==14 && h.recent().stable==11);
    assert(h.recent(7).id==7 && h.recent(7).at==298000 && h.interval_ms()==33);
    h.clear();
    assert(!h.count && !h.interval_ms() && !h.recent().id);
    h.clear();
    h.push(101,43,900000);
    assert(h.count==1 && h.recent().id==15 && h.recent().stable==1 && !h.interval_ms());
    h.push(101,43,933000);
    assert(h.recent().id==16 && h.recent().stable==2 && h.interval_ms()==33);
    assert(wireless::frame_after_input(100000,0,2000));
    assert(!wireless::frame_after_input(99999,100000,0));
    assert(!wireless::frame_after_input(149999,100000,50));
    assert(wireless::frame_after_input(150000,100000,50));
    assert(wireless::input_age_ms(150000,100000)==50);
    assert(wireless::input_age_ms(99000,100000)==-1);
    assert(wireless::input_age_ms(150000,0)==-1);
    return 0;
}
struct BaudFake {
    uint32_t endpoint=250000; bool fail=false; unsigned failures=0; uint8_t failure=255,last_status=255;
    struct Call { uint8_t op; uint32_t baud; bool probe,count; };
    std::vector<Call> calls;
    static bool command(void *context,uint8_t op,uint32_t baud,bool probe,bool count) {
        BaudFake &f=*static_cast<BaudFake*>(context); f.calls.push_back({op,baud,probe,count});
        const bool ok=!f.fail && f.endpoint==baud;
        f.last_status=ok ? 0 : f.endpoint==baud ? f.failure : 255;
        if(!ok && (count || f.last_status!=255)) ++f.failures;
        return ok;
    }
    static uint8_t status(void *context) { return static_cast<BaudFake*>(context)->last_status; }
    sequence::BaudHooks hooks() { return {this,command,status}; }
};
static int review(const std::string &name) {
    BaudFake f; sequence::BaudPolicy p(250000);
    if(name=="retained_after_failure") {
        assert(sequence::post_access(true,true,false,false)==sequence::RETAINED);
        assert(sequence::post_access(false,true,false,false)==sequence::SESSION_CONFLICT);
        assert(sequence::post_access(true,false,false,true)==sequence::INACTIVE);
        assert(sequence::post_access(true,false,true,false)==sequence::UNSUPPORTED);
        assert(sequence::post_access(true,false,true,true)==sequence::EXECUTE);
        auto b=body(); sequence::Player player; Fake device; device.fail_at=1;
        player.accept(b.data(),b.size(),6,0); run(player,device);
        assert(!strcmp(player.inspect(7,b.size(),wireless::get(b.data()+b.size()-4),7),"duplicate"));
        assert(device.sent==1 && !strcmp(player.result.state,"failed"));
    } else if(name=="baud_probe") {
        assert(p.open(f.hooks(),true) && p.confirmed && p.current==250000);
        assert(f.calls.size()==1 && f.calls[0].probe && !f.calls[0].count && !f.failures);
    } else if(name=="baud_fallback") {
        f.endpoint=38400; assert(p.open(f.hooks(),true));
        assert(f.calls.size()==2 && f.calls[0].baud==250000 && f.calls[1].baud==38400);
        assert(!f.calls[1].probe && f.calls[1].count && !f.failures && p.confirmed);
        f.fail=true; assert(!p.open(f.hooks(),true) && f.failures==1);
    } else if(name=="baud_keep") {
        assert(p.open(f.hooks(),true)); f.calls.clear();
        // Wi-Fi loss has no baud transition. Safety release and OTA OPEN keep it.
        assert(p.release(f.hooks()) && p.open(f.hooks(),false));
        assert(f.calls.size()==2 && f.calls[0].baud==250000 && !f.calls[1].probe);
        f.calls.clear(); assert(p.open(f.hooks(),true)); assert(f.calls[0].probe);
    } else if(name=="baud_release_boot") {
        assert(p.release(f.hooks()) && p.confirmed && !f.failures);
        assert(f.calls.size()==3 && f.calls[0].op==wireless::RELEASE && f.calls[0].baud==38400);
        assert(f.calls[1].op==wireless::OPEN && f.calls[1].probe && f.calls[2].op==wireless::RELEASE);
        f.calls.clear(); f.fail=true; assert(!p.release(f.hooks()));
        assert(f.calls.size()==1 && f.failures==1); // never re-probe a confirmed release
    } else if(name=="baud_disabled") {
        sequence::BaudPolicy q(0); f.endpoint=38400;
        assert(q.open(f.hooks(),true) && f.calls.size()==1 && !f.calls[0].probe);
        f.calls.clear(); sequence::BaudPolicy r(250000);
        assert(r.release(f.hooks()) && r.confirmed && f.calls.size()==1);
    } else if(name=="baud_usb_failure") {
        f.fail=true; f.failure=wireless::USB_FAILED;
        assert(!p.open(f.hooks(),true) && p.confirmed && p.current==250000);
        assert(f.calls.size()==1 && f.failures==1); // an ACK error is real, not a baud mismatch
        sequence::BaudPolicy q(250000); f.calls.clear(); f.endpoint=38400;
        assert(!q.release(f.hooks()) && q.confirmed && f.calls.size()==1 && f.failures==2);
    } else if(name=="baud_release_session_mismatch") {
        // Fresh ESP32 reboot while Pro Micro stayed USB-powered at matching baud:
        // RELEASE returns SEQUENCE or SESSION; must fall through to OPEN + RELEASE.
        struct SessionFake {
            uint32_t endpoint; uint8_t mismatch; bool opened=false; bool open_fail=false;
            uint8_t last_status=255;
            std::vector<BaudFake::Call> calls;
            SessionFake(uint32_t ep,uint8_t mm,bool fail_open=false):endpoint(ep),mismatch(mm),open_fail(fail_open) {}
            static bool command(void *context,uint8_t op,uint32_t baud,bool probe,bool count) {
                SessionFake &s=*static_cast<SessionFake*>(context);
                s.calls.push_back({op,baud,probe,count});
                if(baud!=s.endpoint) { s.last_status=255; return false; }
                if(op==wireless::OPEN) {
                    if(s.open_fail) { s.last_status=wireless::USB_FAILED; return false; }
                    s.opened=true; s.last_status=wireless::OK; return true;
                }
                if(!s.opened) { s.last_status=s.mismatch; return false; }
                s.last_status=wireless::OK; return true;
            }
            static uint8_t status(void *context) { return static_cast<SessionFake*>(context)->last_status; }
            sequence::BaudHooks hooks() { return {this,command,status}; }
        };
        for(uint8_t mismatch : {uint8_t(wireless::SEQUENCE), uint8_t(wireless::SESSION)}) {
            // Unconfirmed at 38400 matching endpoint: confirms baud, sends OPEN + RELEASE at 38400.
            SessionFake s(38400,mismatch); sequence::BaudPolicy q(250000);
            assert(q.release(s.hooks()) && q.confirmed && q.current==38400 && s.opened);
            assert(s.calls.size()==3);
            assert(s.calls[0].op==wireless::RELEASE && s.calls[0].baud==38400);
            assert(s.calls[1].op==wireless::OPEN && s.calls[1].baud==38400 && !s.calls[1].probe);
            assert(s.calls[2].op==wireless::RELEASE && s.calls[2].baud==38400);
            // Confirmed at 250000 where Pro Micro lost session: OPEN + RELEASE at 250000.
            SessionFake s2(250000,mismatch); sequence::BaudPolicy r(250000);
            r.confirmed=true; r.current=250000;
            assert(r.release(s2.hooks()) && r.confirmed && r.current==250000 && s2.opened);
            assert(s2.calls.size()==3 && s2.calls[1].op==wireless::OPEN && s2.calls[1].baud==250000 && !s2.calls[1].probe);
            // If OPEN fails, do not attempt the second RELEASE.
            SessionFake s3(38400,mismatch,true); sequence::BaudPolicy u(250000);
            assert(!u.release(s3.hooks()) && u.confirmed && s3.calls.size()==2);
        }
    } else return 1;
    return 0;
}

static int vectors(const char *path) {
    std::ifstream input(path);
    if(!input) { std::cerr << "Cannot open vectors\n"; return 1; }
    std::string line; unsigned count=0, failures=0;
    while(std::getline(input,line)) {
        if(line.empty() || line[0]=='#' || line=="\r") continue;
        std::istringstream fields(line);
        std::string name, hex, expected; int held;
        if(!(fields>>name>>held>>hex>>expected)) { std::cerr << "Bad vector line\n"; return 1; }
        std::vector<uint8_t> body;
        for(size_t i=0;i<hex.size();i+=2) body.push_back(uint8_t(std::stoul(hex.substr(i,2),nullptr,16)));
        const char *actual=sequence::validate(body.data(),body.size(),held!=0);
        sequence::Validator streaming(body.size(),held!=0);
        for(uint8_t byte:body) streaming.feed(&byte,1);
        ++count;
        if(expected!=actual) { ++failures; std::cerr << name << ": expected " << expected << ", got " << actual << '\n'; }
        if(expected!=streaming.code()) { ++failures; std::cerr << name << ": streamed " << streaming.code() << '\n'; }
    }
    std::cout << count << " vectors, " << failures << " failures\n";
    return !count || failures ? 1 : 0;
}
int main(int argc,char **argv) {
    try {
    if(argc==3 && std::string(argv[1])=="vectors") return vectors(argv[2]);
    if(argc==2 && std::string(argv[1])=="frames") return frames();
    if(argc==2 && (std::string(argv[1]).find("baud_")==0 || std::string(argv[1])=="retained_after_failure")) return review(argv[1]);
    if(argc==2) return std::string(argv[1]).find("uart_")==0 ? uart(argv[1]) : player(argv[1]);
    std::cerr << "Unknown case\n"; return 1;
    } catch(const std::exception &e) { std::cerr << e.what() << '\n'; return 1; }
}
