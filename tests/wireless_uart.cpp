#include "wireless_wire.h"
#include <cassert>
#include <cstring>
#include <initializer_list>
#include <cstdlib>
#include <csignal>

static const uint8_t vectors[][wireless::SIZE] = {
    {0xaa,0x55,0x02,0x01,0x12,0x34,0x56,0x78,0x01,0x02,0x03,0x04,0,0,0,0,0,0,0,0,0,0,0,0,0x61,0xe3,0x4c,0xac},
    {0xaa,0x55,0x02,0x02,0x12,0x34,0x56,0x78,0x01,0x02,0x03,0x04,2,0,4,0,0,0,0,0,3,0x7f,0x81,1,0xe7,0xaa,0xe9,0xb5},
    {0xaa,0x55,0x02,0x03,0x12,0x34,0x56,0x78,0x01,0x02,0x03,0x04,0,0,0,0,0,0,0,0,0,0,0,0,0x85,0x27,0x4d,0xd1},
    {0xaa,0x55,0x02,0x04,0x12,0x34,0x56,0x78,0x01,0x02,0x03,0x04,0x12,0x34,0x56,0x78,0,0,0,0,0,0,0,0,0x6b,0x21,0x17,0xb6}
};
static bool parse(const uint8_t *bytes,size_t size,wireless::Packet &out) {
    wireless::Parser parser;
    bool ready=false;
    for(size_t i=0;i<size;++i) ready=parser.feed(bytes[i],10,out) || ready;
    return ready;
}
// Bounded model of the old peer's dispatch, independent of the upgraded encoder.
static uint8_t legacy_dispatch(const uint8_t *bytes,unsigned &hid) {
    wireless::Packet p={};
    if(!parse(bytes,28,p)) return 1;
    if(p.op==1 || p.op==3) { hid+=2; return 0; }
    if(p.op==2 && wireless::valid_report(p.data)) { hid+=2; return 0; }
    return 1;
}
static void wire_vectors() {
    for(unsigned i=0;i<4;++i) {
        wireless::Packet p={};
        assert(parse(vectors[i],28,p));
        assert(p.op==i+1 && p.session==0x12345678 && p.seq==0x01020304);
        uint8_t encoded[28]; wireless::encode(p,encoded);
        assert(!memcmp(encoded,vectors[i],28));
        assert(!parse(vectors[i],27,p));
        encoded[17]^=1; assert(!parse(encoded,28,p));
        memcpy(encoded,vectors[i],28); encoded[2]=3;
        wireless::put(encoded+24,wireless::crc(encoded,24));
        assert(!parse(encoded,28,p));
    }
    unsigned hid=0;
    for(unsigned i=0;i<3;++i) assert(legacy_dispatch(vectors[i],hid)==0);
    assert(hid==6);
    assert(legacy_dispatch(vectors[3],hid)==1 && hid==6);
    uint8_t unknown[28]; memcpy(unknown,vectors[3],28); unknown[3]=99;
    wireless::put(unknown+24,wireless::crc(unknown,24));
    assert(legacy_dispatch(unknown,hid)==1 && hid==6);
}
static void absolute_contract() {
    assert(wireless::ABSOLUTE==4);
    uint8_t data[12]={};
    wireless::put16(data,0x1234); wireless::put16(data+2,0x5678);
    assert(!memcmp(data,vectors[3]+12,12));
    assert(wireless::get16(data)==0x1234 && wireless::get16(data+2)==0x5678);
    assert(wireless::valid_absolute(data,sizeof(data)));
    assert(!wireless::valid_absolute(data,11) && !wireless::valid_absolute(data,13));
    for(unsigned x: {0u,32767u}) for(unsigned y: {0u,32767u}) {
        wireless::put16(data,uint16_t(x)); wireless::put16(data+2,uint16_t(y));
        assert(wireless::valid_absolute(data,12));
        assert(wireless::get16(data)==x && wireless::get16(data+2)==y);
    }
    for(unsigned axis: {0u,2u}) {
        data[axis]|=0x80; assert(!wireless::valid_absolute(data,12)); data[axis]&=0x7f;
    }
    for(unsigned i=4;i<12;++i) {
        data[i]=1; assert(!wireless::valid_absolute(data,12)); data[i]=0;
    }
    wireless::Packet p={}; p.op=wireless::OPEN; p.session=123; p.seq=1;
    wireless::History history; history.remember(p,wireless::OK);
    p.op=wireless::ABSOLUTE; assert(history.inspect(p)==wireless::REJECT);
    ++p.seq; assert(history.inspect(p)==wireless::NEW);
    history.remember(p,wireless::USB_FAILED);
    assert(history.inspect(p)==wireless::DUPLICATE && history.result==wireless::USB_FAILED);
    p.op=wireless::REPORT; assert(history.inspect(p)==wireless::REJECT);
    p.op=wireless::ABSOLUTE; p.data[3]=1; assert(history.inspect(p)==wireless::REJECT);
    p.data[3]=0; --p.seq; assert(history.inspect(p)==wireless::REJECT);
    p.seq=3; ++p.session; assert(history.inspect(p)==wireless::REJECT);
    p.session=0; assert(history.inspect(p)==wireless::REJECT);
}
static void ack_contract() {
    wireless::Packet request={}; request.op=wireless::OPEN; request.session=123; request.seq=1;
    wireless::Packet ack=request; ack.op|=0x80;
    assert(wireless::ack_matches(request,ack) && wireless::ack_success(request,ack));
    assert(wireless::open_capability(ack)==wireless::LEGACY_PROMICRO);
    ack.data[1]=wireless::ABSOLUTE_REVISION; ack.data[2]=wireless::ABSOLUTE_SUPPORT;
    assert(ack.data[1]==1 && ack.data[2]==1);
    assert(wireless::open_capability(ack)==wireless::ABSOLUTE_READY);
    ack.data[2]=0; assert(wireless::open_capability(ack)==wireless::LEGACY_PROMICRO);
    ack.data[2]=3; assert(wireless::open_capability(ack)==wireless::INVALID_CAPABILITY);
    ack.data[2]=1; ack.data[1]=2;
    assert(wireless::open_capability(ack)==wireless::UNSUPPORTED_REVISION);
    ack.data[1]=0; assert(wireless::open_capability(ack)==wireless::INVALID_CAPABILITY);
    ack.data[1]=1;
    for(unsigned i=3;i<12;++i) {
        ack.data[i]=1; assert(wireless::open_capability(ack)==wireless::INVALID_CAPABILITY); ack.data[i]=0;
    }
    ack.data[0]=wireless::USB_FAILED;
    assert(wireless::ack_matches(request,ack) && !wireless::ack_success(request,ack));
    assert(wireless::open_capability(ack)==wireless::UART_USB_UNCONFIRMED);
    ack.data[0]=99; assert(!wireless::ack_success(request,ack)); ack.data[0]=0;
    ++ack.session; assert(!wireless::ack_matches(request,ack)); --ack.session;
    ++ack.seq; assert(!wireless::ack_matches(request,ack)); --ack.seq;
    ack.op=wireless::REPORT|0x80;
    assert(!wireless::ack_matches(request,ack));
    assert(wireless::open_capability(ack)==wireless::INVALID_CAPABILITY);
    ack.op=99; assert(!wireless::ack_success(request,ack));
    // Fixed legacy ACK, independent of the extension-generating code.
    const uint8_t legacy_ack[28]={0xaa,0x55,2,0x81,0x12,0x34,0x56,0x78,1,2,3,4,0,0,0,0,0,0,0,0,0,0,0,0,0x53,0x50,0xd1,0x0f};
    assert(parse(legacy_ack,28,ack) && wireless::open_capability(ack)==wireless::LEGACY_PROMICRO);
}
static void capability_session_contract() {
    wireless::AbsoluteCapability capability;
    wireless::Packet request={}; request.op=wireless::OPEN; request.session=123; request.seq=1;
    wireless::Packet ack=request; ack.op|=0x80; ack.data[1]=1; ack.data[2]=1;
    assert(!capability.ready(123,7,true) && !capability.promicro);
    assert(capability.reason_for(123,7,false)==wireless::RECONNECT_REQUIRED);
    for(unsigned mismatch=0;mismatch<3;++mismatch) {
        auto stale=ack;
        if(mismatch==0) ++stale.seq;
        if(mismatch==1) ++stale.session;
        if(mismatch==2) stale.op=wireless::REPORT|0x80;
        assert(!capability.observe_open(request,stale,7));
        assert(!capability.ready(123,7,true) && !capability.promicro);
    }
    auto relative=request; relative.op=wireless::REPORT;
    auto relative_ack=ack; relative_ack.op=wireless::REPORT|0x80;
    assert(!capability.observe_open(relative,relative_ack,7));
    ack.data[0]=wireless::USB_FAILED; // Includes partial keyboard/mouse neutral submission.
    assert(!capability.observe_open(request,ack,7));
    assert(capability.reason_for(123,7,false)==wireless::UART_USB_UNCONFIRMED);
    ack.data[0]=0;
    assert(capability.observe_open(request,ack,7) && capability.promicro);
    assert(capability.ready(123,7,true));
    assert(!capability.ready(124,7,true) && !capability.ready(123,8,true));
    assert(!capability.ready(123,7,false));
    assert(capability.reason_for(123,8,true)==wireless::RECONNECT_REQUIRED);
    capability.invalidate(wireless::RECONNECT_REQUIRED);
    assert(!capability.ready(123,7,true)); // Old epoch/status cannot restore it.
    capability.reset(); assert(!capability.promicro);
    assert(capability.observe_open(request,ack,8) && capability.ready(123,8,true));
    capability.invalidate(wireless::UART_USB_UNCONFIRMED);
    assert(!capability.ready(123,8,true) && capability.promicro);
    assert(capability.reason_for(123,8,false)==wireless::UART_USB_UNCONFIRMED);
    ack.data[1]=0; ack.data[2]=0;
    assert(capability.observe_open(request,ack,8)); // Legacy relative session remains usable.
    assert(!capability.promicro && capability.reason_for(123,8,true)==wireless::LEGACY_PROMICRO);
    ack.data[1]=2;
    assert(capability.observe_open(request,ack,8));
    assert(!capability.ready(123,8,true) && capability.reason_for(123,8,true)==wireless::UNSUPPORTED_REVISION);
    ack.data[1]=1; ack.data[2]=3;
    assert(capability.observe_open(request,ack,8));
    assert(capability.reason_for(123,8,true)==wireless::INVALID_CAPABILITY);
    assert(!strcmp(wireless::absolute_reason(wireless::ABSOLUTE_READY),"ready"));
    assert(!strcmp(wireless::absolute_reason(wireless::RECONNECT_REQUIRED),"reconnect_required"));
    assert(!strcmp(wireless::absolute_reason(wireless::LEGACY_PROMICRO),"legacy_promicro"));
    assert(!strcmp(wireless::absolute_reason(wireless::UNSUPPORTED_REVISION),"unsupported_revision"));
    assert(!strcmp(wireless::absolute_reason(wireless::INVALID_CAPABILITY),"invalid_capability"));
    assert(!strcmp(wireless::absolute_reason(wireless::UART_USB_UNCONFIRMED),"uart_usb_unconfirmed"));
}
// These are the shared production decisions used by capture's HTTP dispatch.
// HTTP parsing/mutex/UART wiring itself is reviewed, not executed by this harness.
static void typed_capture_contract() {
    wireless::Packet relative={}; relative.op=wireless::REPORT; relative.session=123; relative.seq=2;
    auto position=relative; position.op=wireless::ABSOLUTE;
    assert(wireless::valid_report(relative.data) && wireless::valid_absolute(position.data,12));
    assert(!wireless::same_command(relative,position)); // Identical zero bytes, different operation.
    auto duplicate=position;
    assert(wireless::same_command(position,duplicate));
    duplicate.data[3]=1; assert(!wireless::same_command(position,duplicate));
    duplicate=position; ++duplicate.seq; assert(!wireless::same_command(position,duplicate));
    duplicate=position; ++duplicate.session; assert(!wireless::same_command(position,duplicate));
    wireless::AbsoluteCapability capability;
    auto open=relative; open.op=wireless::OPEN; open.seq=1;
    auto ack=open; ack.op|=0x80; ack.data[1]=1; ack.data[2]=1;
    assert(capability.observe_open(open,ack,7));
    assert(capability.ready(position.session,7,true));
    assert(!capability.ready(position.session,8,true));
    assert(!capability.ready(position.session,7,false));
    ack=position; ack.op|=0x80;
    assert(wireless::ack_success(position,ack));
    ack.op=wireless::REPORT|0x80; assert(!wireless::ack_success(position,ack));
}
static void no_replay_contract() {
    for(uint8_t op: {wireless::OPEN,wireless::REPORT,wireless::RELEASE,wireless::ABSOLUTE}) {
        wireless::Packet request={}; request.op=op; request.session=123; request.seq=2;
        for(uint8_t status: {wireless::OK,wireless::USB_FAILED,wireless::BAD}) {
            wireless::History history; history.remember(request,status);
            assert(history.inspect(request)==wireless::DUPLICATE && history.result==status);
            for(uint8_t other: {wireless::OPEN,wireless::REPORT,wireless::RELEASE,wireless::ABSOLUTE}) {
                auto changed=request; changed.op=other;
                assert(history.inspect(changed)==(op==other ? wireless::DUPLICATE : wireless::REJECT));
            }
            auto ack=request; ack.op|=0x80; ack.data[0]=status;
            assert(wireless::ack_matches(request,ack));
            assert(wireless::ack_success(request,ack)==(status==wireless::OK));
            ++ack.seq; assert(!wireless::ack_matches(request,ack)); --ack.seq;
            ++ack.session; assert(!wireless::ack_matches(request,ack)); --ack.session;
            ack.op=request.op; assert(!wireless::ack_matches(request,ack));
        }
    }
}
int main() {
#ifdef _WIN32
    _set_error_mode(_OUT_TO_STDERR);
    std::signal(SIGABRT,[](int) { std::_Exit(1); });
#endif
    wire_vectors(); absolute_contract(); ack_contract(); capability_session_contract(); typed_capture_contract(); no_replay_contract();
    wireless::Packet p = {};
    p.op = wireless::OPEN; p.session = 123; p.seq = 1;
    uint8_t bytes[wireless::SIZE]; wireless::encode(p, bytes);
    wireless::Parser parser; wireless::Packet out = {};
    for (unsigned i = 0; i < wireless::SIZE; ++i) {
        bool ready = parser.feed(bytes[i], 10, out);
        assert(ready == (i == wireless::SIZE - 1));
    }
    assert(out.session == 123 && out.seq == 1);
    bytes[17] ^= 1;
    for (auto c : bytes) assert(!parser.feed(c, 20, out));
    wireless::encode(p, bytes);
    parser.feed(bytes[0], 30, out); parser.feed(bytes[1], 30, out);
    assert(!parser.feed(99, 200, out)); // expires incomplete frame
    for (unsigned i=0;i<wireless::SIZE;i++) parser.feed(bytes[i], 210, out);
    assert(out.seq == 1);
    // 1-byte slide recovery: false sync+version prefix overlapping a valid packet.
    {
        wireless::Parser slide; wireless::Packet recovered = {};
        const uint8_t false_prefix[] = {0xaa, 0x55, 0x02, 0x99, 0x11, 0x22};
        for (auto c : false_prefix) assert(!slide.feed(c, 300, recovered));
        bool found = false;
        for (unsigned i = 0; i < wireless::SIZE; ++i) {
            if (slide.feed(bytes[i], 305, recovered)) {
                assert(i == wireless::SIZE - 1);
                found = true;
            }
        }
        assert(found && recovered.op == wireless::OPEN && recovered.session == 123 && recovered.seq == 1);
    }
    // Frame-start timeout anchoring: slow inter-byte trickle (>50 ms total) must expire.
    {
        wireless::Parser slow; wireless::Packet expired = {};
        assert(!slow.feed(bytes[0], 1000, expired));
        assert(!slow.feed(bytes[1], 1030, expired));
        assert(!slow.feed(bytes[2], 1051, expired)); // 51 ms since frame start (1000) -> expired!
        // Immediately feeding a fresh valid packet starting at t=1052 succeeds.
        bool found = false;
        for (unsigned i = 0; i < wireless::SIZE; ++i) {
            if (slow.feed(bytes[i], 1052, expired)) found = true;
        }
        assert(found && expired.seq == 1);
    }
    wireless::History history;
    assert(history.inspect(p) == wireless::NEW);
    history.remember(p, wireless::OK);
    assert(history.inspect(p) == wireless::DUPLICATE);
    p.data[0]=1; assert(history.inspect(p) == wireless::REJECT);
    p.data[0]=0; p.seq=0; assert(history.inspect(p) == wireless::REJECT);
    p.seq=2; p.op=wireless::REPORT; assert(history.inspect(p) == wireless::NEW);
    p.session=999; assert(history.inspect(p) == wireless::REJECT);
    p.op=wireless::OPEN; assert(history.inspect(p) == wireless::NEW);
    assert(wireless::valid_report(p.data));
    p.data[1]=1; assert(!wireless::valid_report(p.data));
}
