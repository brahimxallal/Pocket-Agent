#pragma once
#include "wireless_wire.h"

namespace sequence {
// Pure stop/lease policy; kept independent of ESP-IDF for native tests.
inline bool input_retry_allowed(uint8_t op,bool killed,bool gpio_low,uint32_t started_epoch,
                                uint32_t current_epoch,bool online,bool updating,bool cancelled) {
    if(op!=wireless::REPORT && op!=wireless::ABSOLUTE) return true;
    return !killed && !gpio_low && started_epoch==current_epoch && online && !updating && !cancelled;
}
inline bool lease_expired(int64_t now,int64_t renewed) { return now-renewed>=2500000; }
enum PostAccess { SESSION_CONFLICT, RETAINED, INACTIVE, UNSUPPORTED, EXECUTE };
inline PostAccess post_access(bool same_session,bool duplicate,bool active,bool capable) {
    if(!same_session) return SESSION_CONFLICT;
    if(duplicate) return RETAINED;
    if(!active) return INACTIVE;
    if(!capable) return UNSUPPORTED;
    return EXECUTE;
}
struct BaudHooks {
    void *context;
    bool (*command)(void *,uint8_t,uint32_t,bool,bool); // op, baud, short probe, count failure
    uint8_t (*status)(void *); // 255 means no matching ACK; other values confirm baud
};
struct BaudPolicy {
    uint32_t current=38400,fast; bool confirmed=false;
    explicit BaudPolicy(uint32_t fast_baud):fast(fast_baud) {}
    bool open(const BaudHooks &h,bool reconnect) {
        if(confirmed && !reconnect) return h.command(h.context,wireless::OPEN,current,false,true);
        if(fast && fast!=38400) {
            current=fast;
            const bool ok=h.command(h.context,wireless::OPEN,current,true,false);
            if(ok || h.status(h.context)!=255) { confirmed=true; return ok; }
        }
        current=38400;
        const bool ok=h.command(h.context,wireless::OPEN,current,false,true);
        if(ok || h.status(h.context)!=255) confirmed=true;
        return ok;
    }
    bool release(const BaudHooks &h) {
        if(h.command(h.context,wireless::RELEASE,current,false,confirmed)) { confirmed=true; return true; }
        const uint8_t st=h.status(h.context);
        if(st==wireless::SEQUENCE || st==wireless::SESSION) {
            confirmed=true;
            if(!open(h,false)) return false;
            return h.command(h.context,wireless::RELEASE,current,false,true);
        }
        if(st!=255) { confirmed=true; return false; }
        if(confirmed || !open(h,false)) return false;
        return h.command(h.context,wireless::RELEASE,current,false,true);
    }
};
static const size_t HEADER=32, STEP=16, TRAILER=4, MAX_BODY=HEADER+STEP*1024+TRAILER;
inline bool holds_input(const uint8_t *p) {
    if(p[0] || p[8]) return true;
    for(unsigned i=2;i<8;++i) if(p[i]) return true;
    return false;
}
inline bool valid_length(size_t n) {
    return n>=HEADER+STEP+TRAILER && n<=MAX_BODY && (n-HEADER-TRAILER)%STEP==0;
}
// A second POST may arrive during playback. Validate it with bounded scratch
// storage, without overwriting the single body buffer owned by the player.
struct Validator {
    uint8_t header[HEADER]={},step[STEP]={},trailer[TRAILER]={};
    size_t size,received=0; bool held,step_bad=false,gap_bad=false,absolute=false,relative_seen=false,requires_unheld=false;
    uint32_t checksum=0xffffffff,total=0;
    Validator(size_t n,bool initially_held):size(n),held(initially_held) {}
    void feed(const uint8_t *bytes,size_t n) {
        while(n--) {
            const uint8_t byte=*bytes++; const size_t at=received++;
            if(!valid_length(size) || at>=size) continue;
            if(at<size-TRAILER) {
                checksum^=byte;
                for(unsigned bit=0;bit<8;++bit) checksum=(checksum>>1)^((checksum&1)?0xedb88320:0);
            }
            if(at<HEADER) header[at]=byte;
            else if(at>=size-TRAILER) trailer[at-(size-TRAILER)]=byte;
            else {
                const size_t i=(at-HEADER)%STEP; step[i]=byte;
                if(i!=STEP-1) continue;
                const uint16_t delay=wireless::get16(step+2);
                if(step[1] || delay>10000) step_bad=true;
                if(step[0]==wireless::REPORT) {
                    relative_seen=true;
                    if(!wireless::valid_report(step+4)) step_bad=true;
                    held=holds_input(step+4);
                } else if(step[0]==wireless::ABSOLUTE) {
                    absolute=true;
                    if(!relative_seen && delay>1000) requires_unheld=true;
                    if(!wireless::valid_absolute(step+4,12)) step_bad=true;
                } else step_bad=true;
                gap_bad=gap_bad || (held && delay>1000); total+=20+delay;
            }
        }
    }
    const char *code(bool initially_held=false) const {
        if(!valid_length(size) || received!=size) return "bad_length";
        if(memcmp(header,"PKS1",4)) return "bad_magic";
        if(~checksum!=wireless::get(trailer)) return "bad_crc";
        if(!wireless::get(header+20) || wireless::get16(header+26) || wireless::get(header+28)) return "bad_header";
        if(wireless::get16(header+24)!=(size-HEADER-TRAILER)/STEP) return "bad_count";
        if(step_bad) return "bad_step";
        if(gap_bad || (initially_held && requires_unheld)) return "hold_gap";
        return total>60000 ? "too_long" : "ok";
    }
};
inline const char *validate(const uint8_t *body,size_t n,bool initially_held=false) {
    Validator validator(n,initially_held); validator.feed(body,n); return validator.code();
}

struct Hooks {
    void *context;
    uint8_t (*send)(void *,uint8_t,const uint8_t *);
    int64_t (*now)(void *);
    void (*sleep)(void *,uint32_t);
    const char *(*stop_reason)(void *);
    bool (*release)(void *);
};
struct Result {
    uint32_t seq=0; const char *state="running"; unsigned completed=0,count=0;
    int released=-1; unsigned uart_status=0; const char *reason=""; int64_t elapsed_ms=0;
};
// Called WITHOUT the controller lock. Hooks here may read only atomic gate state.
inline void wait_until(const Hooks &h,int64_t deadline) {
    while(!*h.stop_reason(h.context)) {
        const int64_t left=deadline-h.now(h.context);
        if(left<=0) break;
        h.sleep(h.context,uint32_t(left>10000 ? 10000 : left));
    }
}
struct Player {
    Result result; bool present=false; int64_t wake_us=0;
    const uint8_t *body=nullptr; size_t length=0; uint32_t crc=0; int64_t started_us=0;
    bool running() const { return present && !strcmp(result.state,"running"); }
    // The caller validates the body/session/capability first and owns its storage
    // until terminal state. All player access is serialized by the controller lock.
    const char *inspect(uint32_t seq,size_t size,uint32_t checksum,uint32_t network_seq) const {
        if(present && seq==network_seq && seq==result.seq && size==length && checksum==crc) return "duplicate";
        if(running()) return "busy";
        return network_seq!=UINT32_MAX && seq==network_seq+1 ? "accepted" : "sequence";
    }
    const char *accept(const uint8_t *b,size_t size,uint32_t network_seq,int64_t now) {
        const uint32_t seq=wireless::get(b+20), checksum=wireless::get(b+size-TRAILER);
        const char *decision=inspect(seq,size,checksum,network_seq);
        if(strcmp(decision,"accepted")) return decision;
        body=b; length=size; crc=checksum; started_us=wake_us=now; present=true;
        result=Result{}; result.seq=seq; result.count=wireless::get16(b+24);
        return decision;
    }
    void abort(const Hooks &h,const char *state,const char *reason) {
        if(!running()) return;
        result.state=state; result.reason=reason; result.released=h.release(h.context)?1:0;
        result.elapsed_ms=(h.now(h.context)-started_us)/1000;
    }
    // One report per tick; never sleeps while the caller holds its control mutex.
    void tick(const Hooks &h) {
        if(!running()) return;
        const char *reason=h.stop_reason(h.context);
        if(*reason) { abort(h,"cancelled",reason); return; }
        const int64_t now=h.now(h.context);
        if(now<wake_us) return;
        if(result.completed==result.count) {
            result.state="done"; result.elapsed_ms=(now-started_us)/1000; return;
        }
        const uint8_t *step=body+HEADER+result.completed*STEP;
        result.uart_status=h.send(h.context,step[0],step+4);
        if(result.uart_status!=wireless::OK) { abort(h,"failed","uart_unconfirmed"); return; }
        ++result.completed; wake_us=h.now(h.context)+int64_t(wireless::get16(step+2))*1000;
        result.elapsed_ms=(h.now(h.context)-started_us)/1000;
        if(result.completed==result.count && !wireless::get16(step+2)) result.state="done";
    }
    void forget() { present=false; }
};
enum ExchangeAction { WAIT, RETRY, EXPIRED, COMPLETE };
struct UartExchange {
    wireless::Packet request,ack={}; uint8_t bytes[wireless::SIZE];
    int64_t start; uint32_t budget,retry_after; bool retried=false,matched=false;
    UartExchange(const wireless::Packet &p,int64_t now,uint32_t limit=250000,uint32_t retry=60000):
        request(p),start(now),budget(limit),retry_after(retry) { wireless::encode(p,bytes); }
    ExchangeAction poll(int64_t now) {
        if(matched) return COMPLETE;
        if(now-start>=budget) return EXPIRED;
        if(retry_after && !retried && now-start>=retry_after) { retried=true; return RETRY; }
        return WAIT;
    }
    uint32_t remaining(int64_t now) const {
        const uint32_t boundary=retry_after && !retried && retry_after<budget ? retry_after : budget;
        const int64_t left=start+boundary-now;
        return left>0 && !matched ? uint32_t(left) : 0;
    }
    bool receive(const wireless::Packet &packet,int64_t now) {
        if(matched || now-start>=budget || !wireless::ack_matches(request,packet)) return false;
        ack=packet; matched=true; return true;
    }
};
}
