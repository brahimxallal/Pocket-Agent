#pragma once
#include <stdint.h>
#include <stddef.h>
#include <string.h>

namespace wireless {
static const size_t SIZE = 28;
enum { OPEN=1, REPORT=2, RELEASE=3, ABSOLUTE=4, OK=0, BAD=1, SESSION=2, SEQUENCE=3, USB_FAILED=4 };
enum { ABSOLUTE_REVISION=1, ABSOLUTE_SUPPORT=1 };
enum AbsoluteReason { ABSOLUTE_READY, RECONNECT_REQUIRED, LEGACY_PROMICRO,
                      UNSUPPORTED_REVISION, INVALID_CAPABILITY, UART_USB_UNCONFIRMED };
enum Decision { NEW, DUPLICATE, REJECT };
struct Packet { uint8_t op; uint32_t session, seq; uint8_t data[12]; };
inline uint32_t crc(const uint8_t *p, size_t n) {
    uint32_t v=0xffffffff;
    while(n--) { v ^= *p++; for(int i=0;i<8;i++) v=(v>>1)^((v&1)?0xedb88320:0); }
    return ~v;
}
inline void put(uint8_t *p, uint32_t n) { for(int i=3;i>=0;i--) {p[i]=uint8_t(n); n>>=8;} }
inline uint32_t get(const uint8_t *p) { return uint32_t(p[0])<<24 | uint32_t(p[1])<<16 | uint32_t(p[2])<<8 | p[3]; }
inline void put16(uint8_t *p,uint16_t n) { p[0]=uint8_t(n>>8); p[1]=uint8_t(n); }
inline uint16_t get16(const uint8_t *p) { return uint16_t(p[0])<<8 | p[1]; }
inline bool valid_absolute(const uint8_t *p,size_t n) {
    if(n!=12 || (p[0]&0x80) || (p[2]&0x80)) return false;
    for(size_t i=4;i<12;++i) if(p[i]) return false;
    return true;
}
inline bool same_command(const Packet &a,const Packet &b) {
    return a.op==b.op && a.session==b.session && a.seq==b.seq && !memcmp(a.data,b.data,12);
}
inline bool ack_matches(const Packet &request,const Packet &ack) {
    return ack.op==(request.op|0x80) && ack.session==request.session && ack.seq==request.seq;
}
inline bool ack_success(const Packet &request,const Packet &ack) {
    return ack_matches(request,ack) && ack.data[0]==OK;
}
// Only a matched OPEN ACK may be used as session evidence by the caller.
inline AbsoluteReason open_capability(const Packet &ack) {
    if(ack.op!=(OPEN|0x80)) return INVALID_CAPABILITY;
    if(ack.data[0]!=OK) return UART_USB_UNCONFIRMED;
    bool legacy=true;
    for(size_t i=1;i<12;++i) legacy=legacy && ack.data[i]==0;
    if(legacy) return LEGACY_PROMICRO;
    if(ack.data[1]==0) return INVALID_CAPABILITY;
    if(ack.data[1]!=ABSOLUTE_REVISION) return UNSUPPORTED_REVISION;
    if(ack.data[2]&~ABSOLUTE_SUPPORT) return INVALID_CAPABILITY;
    for(size_t i=3;i<12;++i) if(ack.data[i]) return INVALID_CAPABILITY;
    return ack.data[2]&ABSOLUTE_SUPPORT ? ABSOLUTE_READY : LEGACY_PROMICRO;
}
inline const char *absolute_reason(AbsoluteReason reason) {
    switch(reason) {
        case ABSOLUTE_READY: return "ready";
        case RECONNECT_REQUIRED: return "reconnect_required";
        case LEGACY_PROMICRO: return "legacy_promicro";
        case UNSUPPORTED_REVISION: return "unsupported_revision";
        case INVALID_CAPABILITY: return "invalid_capability";
        case UART_USB_UNCONFIRMED: return "uart_usb_unconfirmed";
    }
    return "invalid_capability";
}
// Capture-side evidence; no coordinates or additional AVR endpoint state.
struct AbsoluteCapability {
    uint32_t session=0, epoch=0;
    bool promicro=false;
    AbsoluteReason reason=RECONNECT_REQUIRED;
    void reset() { session=0; epoch=0; promicro=false; reason=RECONNECT_REQUIRED; }
    void invalidate(AbsoluteReason why) { reason=why; }
    bool observe_open(const Packet &request,const Packet &ack,uint32_t link_epoch) {
        if(request.op!=OPEN || !request.session || !request.seq || !ack_matches(request,ack)) return false;
        if(!ack_success(request,ack)) { invalidate(UART_USB_UNCONFIRMED); return false; }
        session=request.session; epoch=link_epoch;
        reason=open_capability(ack); promicro=reason==ABSOLUTE_READY;
        return true; // Legacy/malformed extensions still permit relative control.
    }
    AbsoluteReason reason_for(uint32_t current_session,uint32_t current_epoch,bool active) const {
        if(reason==UART_USB_UNCONFIRMED) return reason;
        if(!active || session!=current_session || epoch!=current_epoch) return RECONNECT_REQUIRED;
        return reason;
    }
    bool ready(uint32_t current_session,uint32_t current_epoch,bool active) const {
        return promicro && reason_for(current_session,current_epoch,active)==ABSOLUTE_READY;
    }
};
inline void encode(const Packet &p, uint8_t *b) {
    b[0]=0xaa; b[1]=0x55; b[2]=2; b[3]=p.op;
    put(b+4,p.session); put(b+8,p.seq); memcpy(b+12,p.data,12); put(b+24,crc(b,24));
}
inline bool valid_report(const uint8_t *p) {
    if(p[1] || (p[8]&~7) || p[9]==128 || p[10]==128 || p[11]==128) return false;
    for(int i=2;i<8;i++) {
        if(p[i] && (p[i]<4 || p[i]>0x73)) return false;
        for(int j=2;j<i;j++) if(p[i] && p[i]==p[j]) return false;
    }
    return true;
}
struct Parser {
    uint8_t b[SIZE]; size_t n=0; uint32_t at=0;
    void resync(size_t start,uint32_t now) {
        for(size_t i=start;i<n;++i) {
            if(b[i]!=0xaa) continue;
            if(i+1==n) { b[0]=0xaa; n=1; at=now; return; }
            if(b[i+1]!=0x55) continue;
            if(i+2<n && b[i+2]!=2) continue;
            memmove(b,b+i,n-i); n-=i; at=now; return;
        }
        n=0;
    }
    bool feed(uint8_t c,uint32_t now,Packet &p) {
        if(n && uint32_t(now-at)>50) n=0;
        if(n==0) {
            if(c!=0xaa) return false;
            b[0]=c; n=1; at=now; return false;
        }
        if(n==1) {
            if(c==0x55) { b[1]=c; n=2; return false; }
            if(c==0xaa) { b[0]=c; at=now; return false; }
            n=0; return false;
        }
        if(n==2 && c!=2) {
            if(c==0xaa) { b[0]=c; n=1; at=now; return false; }
            n=0; return false;
        }
        b[n++]=c;
        if(n<SIZE) return false;
        if(b[2]!=2 || crc(b,24)!=get(b+24)) {
            resync(1,now);
            return false;
        }
        n=0;
        p.op=b[3]; p.session=get(b+4); p.seq=get(b+8); memcpy(p.data,b+12,12); return true;
    }
};
struct History {
    Packet last={}; bool present=false; uint8_t result=BAD;
    Decision inspect(const Packet &p) const {
        if(!p.session || !p.seq) return REJECT;
        if(!present) return p.op==OPEN ? NEW : REJECT;
        if(p.session!=last.session) return p.op==OPEN ? NEW : REJECT;
        if(p.seq<last.seq) return REJECT;
        if(p.seq==last.seq) return same_command(p,last) ? DUPLICATE : REJECT;
        return NEW;
    }
    void remember(const Packet &p,uint8_t status) { last=p; result=status; present=true; }
};
// Bounded capture metadata; the caller supplies the completed-frame CRC/time.
struct FrameRecord { uint64_t id=0; size_t size=0; uint32_t crc=0,stable=0; int64_t at=0; };
struct FrameHistory {
    FrameRecord records[8]; unsigned count=0,next=0;
    uint64_t last_id=0;
    const FrameRecord &recent(unsigned back=0) const { return records[(next+7-back)%8]; }
    void clear() {
        for(auto &record:records) record=FrameRecord();
        count=0; next=0;
    }
    void push(size_t size,uint32_t crc,int64_t at) {
        FrameRecord frame; frame.id=++last_id;
        frame.size=size; frame.crc=crc; frame.at=at; frame.stable=1;
        if(count && recent().size==size && recent().crc==crc)
            frame.stable=recent().stable==UINT32_MAX ? UINT32_MAX : recent().stable+1;
        records[next]=frame; next=(next+1)%8; if(count<8) ++count;
    }
    int64_t interval_ms() const { return count>1 ? (recent().at-recent(1).at)/1000 : 0; }
};
inline bool frame_after_input(int64_t frame_at,int64_t input_at,unsigned gap_ms) {
    return !input_at || frame_at-input_at>=int64_t(gap_ms)*1000;
}
inline int64_t input_age_ms(int64_t now,int64_t input_at) {
    return input_at ? (now-input_at)/1000 : -1;
}
}
