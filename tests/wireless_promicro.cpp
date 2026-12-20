// Executes the actual firmware loop against synthetic UART and USB endpoints.
#include "../firmware/promicro_hid/src/main.cpp"
#include <cassert>
#include <string>
#include <map>
#include <cstdlib>
#include <csignal>
static void packet_command(const wireless::Packet &p) {
    uint8_t bytes[wireless::SIZE]; wireless::encode(p,bytes);
    for(auto c:bytes) Serial1.incoming.push_back(c);
    loop();
}
static void command(uint8_t op,uint32_t seq,uint8_t usage=0,int8_t dx=0) {
    wireless::Packet p={}; p.op=op; p.session=123; p.seq=seq;
    p.data[2]=usage; p.data[9]=uint8_t(dx);
    packet_command(p);
}
static wireless::Packet absolute(uint32_t seq,uint16_t x=0x1234,uint16_t y=0x5678) {
    wireless::Packet p={}; p.op=wireless::ABSOLUTE; p.session=123; p.seq=seq;
    wireless::put16(p.data,x); wireless::put16(p.data+2,y); return p;
}
static wireless::Packet last_ack(uint8_t op,uint32_t seq,uint8_t status,uint32_t session=123) {
    assert(Serial1.outgoing.size()>=wireless::SIZE);
    wireless::Parser reader; wireless::Packet ack={};
    for(size_t i=Serial1.outgoing.size()-wireless::SIZE;i<Serial1.outgoing.size();++i)
        assert(reader.feed(Serial1.outgoing[i],fake_ms,ack)==(i+1==Serial1.outgoing.size()));
    assert(ack.op==(op|0x80) && ack.seq==seq && ack.session==session && ack.data[0]==status);
    return ack;
}
static bool neutral_report(const std::vector<uint8_t> &r) {
    for(size_t i=1;i<r.size();i++) if(r[i]) return false;
    return true;
}
static void only_neutral_since(size_t start) {
    assert(HID().reports.size()>start);
    for(size_t i=start;i<HID().reports.size();++i) {
        assert(HID().reports[i][0]==1 || HID().reports[i][0]==2);
        assert(neutral_report(HID().reports[i]));
    }
}
// Parse the registered short HID items, including inherited globals and locals.
static void descriptor_contract() {
    unsigned id=0,size=0,count=0,page=0,min=0,max=0,absolute_fields=0;
    std::vector<unsigned> usages;
    std::map<unsigned,unsigned> bits;
    const auto &bytes=HID().descriptor_bytes;
    for(size_t i=0;i<bytes.size();) {
        const unsigned prefix=bytes[i++], n=(prefix&3)==3 ? 4 : prefix&3;
        assert(prefix!=0xfe && i+n<=bytes.size());
        unsigned value=0;
        for(unsigned j=0;j<n;++j) value|=unsigned(bytes[i++])<<(j*8);
        const unsigned type=(prefix>>2)&3,tag=prefix>>4;
        if(type==1) {
            if(tag==0) page=value;
            else if(tag==1) min=value;
            else if(tag==2) max=value;
            else if(tag==7) size=value;
            else if(tag==8) id=value;
            else if(tag==9) count=value;
        } else if(type==2 && tag==0) usages.push_back(value);
        else if(type==0) {
            if(tag==8) {
                const unsigned offset=bits[id]; bits[id]+=size*count;
                if(id==7) {
                    ++absolute_fields;
                    if(offset==8) {
                        assert(page==1 && min==0 && max==32767 && size==16 && count==2);
                        assert(value==2); // Data, Variable, Absolute.
                        assert((usages==std::vector<unsigned>{0x30,0x31}));
                    } else {
                        assert(offset==0 || offset==40);
                        assert(size*count==8 && (value&1)); // Constant button/wheel padding.
                    }
                }
                if(id==2 && offset==8) assert((value&7)==6 && size==8 && count==3);
            }
            usages.clear();
        }
    }
    assert(bits.size()==3 && bits[1]==64 && bits[2]==32 && bits[7]==48);
    assert(absolute_fields==3);
}
int main(int argc,char **argv) {
#ifdef _WIN32
    _set_error_mode(_OUT_TO_STDERR); // Assertion failures must not open a CRT dialog.
    std::signal(SIGABRT,[](int) { std::_Exit(1); });
#endif
    assert(argc==2);
    assert(HID().descriptors==1); // Registered before setup/USB attach.
    assert(HID().reports.empty() && Serial1.outgoing.empty());
    const std::string test=argv[1];
    if(test=="descriptor") { descriptor_contract(); return 0; }
    setup(); loop(); command(wireless::OPEN,1);
    assert(!recovery);
    HID().reports.clear();
    if(test=="duplicate") {
        command(wireless::REPORT,2,0,12);
        assert(HID().reports.size()==2);
        command(wireless::REPORT,2,0,12);
        command(wireless::REPORT,2,0,13); // same sequence, different motion
        assert(HID().reports.size()==2);
    } else if(test=="watchdog") {
        command(wireless::REPORT,2,4); assert(held);
        fake_ms+=1501; loop();
        assert(!held && HID().reports.size()==4);
        assert(neutral_report(HID().reports[2]) && neutral_report(HID().reports[3]));
        fake_ms+=1501; loop(); assert(HID().reports.size()==4);
    } else if(test=="usb_recovery") {
        command(wireless::REPORT,2,4);
        USBDevice.active=false; fake_ms+=100; loop();
        assert(recovery && !held);
        USBDevice.active=true; fake_ms+=100; loop();
        assert(!recovery);
        assert(neutral_report(HID().reports[2]) && neutral_report(HID().reports[3]));
    } else if(test=="failed_submission") {
        HID().failures=1;
        command(wireless::REPORT,2,4,12);
        assert(recovery);
        const size_t sent=HID().reports.size();
        fake_ms+=100; loop();
        assert(!recovery && HID().reports.size()==sent+2);
        assert(neutral_report(HID().reports[sent]) && neutral_report(HID().reports[sent+1]));
        command(wireless::REPORT,2,4,12); // failed result retained, never replayed
        assert(HID().reports.size()==sent+2);
    } else if(test=="malformed") {
        command(wireless::REPORT,2,255);
        assert(HID().reports.empty());
        command(wireless::REPORT,3,4);
        assert(HID().reports.size()==2);
    } else if(test=="open_capability") {
        const auto ack=last_ack(wireless::OPEN,1,wireless::OK);
        assert(wireless::open_capability(ack)==wireless::ABSOLUTE_READY);
        command(wireless::OPEN,1); // Extra ACK bytes do not change duplicate behavior.
        assert(HID().reports.empty());
        assert(wireless::open_capability(last_ack(wireless::OPEN,1,wireless::OK))==wireless::ABSOLUTE_READY);
    } else if(test=="open_failed") {
        HID().returns[2].push_back(4);
        command(wireless::OPEN,2);
        const auto ack=last_ack(wireless::OPEN,2,wireless::USB_FAILED);
        for(unsigned i=1;i<12;++i) assert(ack.data[i]==0);
        assert(recovery);
    } else if(test=="absolute") {
        command(wireless::REPORT,2,4); assert(held);
        fake_ms+=1000; const size_t start=HID().reports.size();
        packet_command(absolute(3)); last_ack(wireless::ABSOLUTE,3,wireless::OK);
        assert(HID().reports.size()==start+1 && held && last_input==fake_ms);
        assert((HID().reports.back()==std::vector<uint8_t>{7,0,0x34,0x12,0x78,0x56,0}));
        fake_ms+=1000; loop(); assert(held); // Successful position refreshes watchdog.
        packet_command(absolute(4,32767,0));
        assert((HID().reports.back()==std::vector<uint8_t>{7,0,0xff,0x7f,0,0,0}));
    } else if(test=="absolute_invalid") {
        uint32_t seq=2;
        for(unsigned i: {0u,2u,4u,5u,6u,7u,8u,9u,10u,11u}) {
            auto p=absolute(seq++); p.data[i]=i<4 ? 0x80 : 1;
            packet_command(p); last_ack(p.op,p.seq,wireless::BAD);
        }
        command(99,seq); last_ack(99,seq,wireless::BAD);
        assert(HID().reports.empty());
    } else if(test=="absolute_duplicate") {
        auto p=absolute(2,0,0); packet_command(p); last_ack(p.op,p.seq,wireless::OK);
        packet_command(p); last_ack(p.op,p.seq,wireless::OK);
        auto collision=p; collision.data[3]=1;
        packet_command(collision); last_ack(p.op,p.seq,wireless::SEQUENCE);
        collision=p; collision.op=wireless::REPORT;
        packet_command(collision); last_ack(collision.op,p.seq,wireless::SEQUENCE);
        collision=p; collision.session=124; packet_command(collision);
        packet_command(p); last_ack(p.op,p.seq,wireless::OK);
        assert(HID().reports.size()==1);
    } else if(test=="absolute_failed" || test=="absolute_short" || test=="absolute_usb_off") {
        command(wireless::REPORT,2,4); assert(held);
        const uint32_t before=last_input; fake_ms+=10;
        if(test=="absolute_usb_off") USBDevice.active=false;
        else HID().returns[7].push_back(test=="absolute_failed" ? -1 : 6);
        auto p=absolute(3); packet_command(p); last_ack(p.op,p.seq,wireless::USB_FAILED);
        assert(recovery && !held && last_input==before);
        const size_t sent=HID().reports.size();
        packet_command(p); last_ack(p.op,p.seq,wireless::USB_FAILED);
        assert(HID().reports.size()==sent);
        USBDevice.active=true; fake_ms+=100; loop(); assert(!recovery);
        only_neutral_since(sent);
        const size_t recovered=HID().reports.size();
        packet_command(p); last_ack(p.op,p.seq,wireless::USB_FAILED);
        assert(HID().reports.size()==recovered);
    } else if(test=="absolute_release" || test=="absolute_open" || test=="absolute_watchdog" || test=="absolute_recovery") {
        command(wireless::REPORT,2,4); packet_command(absolute(3));
        last_ack(wireless::ABSOLUTE,3,wireless::OK);
        const size_t start=HID().reports.size();
        if(test=="absolute_release") command(wireless::RELEASE,4);
        else if(test=="absolute_open") command(wireless::OPEN,4);
        else if(test=="absolute_watchdog") { fake_ms+=1500; loop(); }
        else {
            USBDevice.active=false; fake_ms+=100; loop();
            USBDevice.active=true; fake_ms+=100; loop();
        }
        assert(!held && !recovery); only_neutral_since(start);
        const size_t end=HID().reports.size(); fake_ms+=1600; loop();
        assert(HID().reports.size()==end);
    } else if(test=="absolute_invalid_watchdog") {
        command(wireless::REPORT,2,4);
        fake_ms+=1000; auto p=absolute(3); p.data[4]=1; packet_command(p);
        last_ack(p.op,p.seq,wireless::BAD);
        fake_ms+=500; loop(); assert(!held); only_neutral_since(2);
        HID().reports.clear(); packet_command(absolute(4));
        assert(!held && HID().reports.size()==1); // A move never restores an expired hold.
    } else if(test=="absolute_click_press_keyboard_short" || test=="absolute_click_press_mouse_short" ||
              test=="absolute_click_release_keyboard_short" || test=="absolute_click_release_mouse_short") {
        packet_command(absolute(2)); last_ack(wireless::ABSOLUTE,2,wireless::OK);
        wireless::Packet press={}; press.op=wireless::REPORT; press.session=123; press.seq=3; press.data[8]=1;
        const bool release=test.find("release")!=std::string::npos;
        if(release) { packet_command(press); last_ack(press.op,press.seq,wireless::OK); assert(held); }
        auto failing=press;
        if(release) { failing.seq=4; failing.data[8]=0; }
        const unsigned id=test.find("keyboard")!=std::string::npos ? 1 : 2;
        HID().returns[id].push_back(id==1 ? 8 : 4);
        packet_command(failing); last_ack(failing.op,failing.seq,wireless::USB_FAILED);
        assert(recovery && !held);
        const size_t sent=HID().reports.size();
        packet_command(failing); last_ack(failing.op,failing.seq,wireless::USB_FAILED);
        assert(HID().reports.size()==sent);
        auto collision=absolute(failing.seq,0,0);
        packet_command(collision); last_ack(collision.op,collision.seq,wireless::SEQUENCE);
        assert(HID().reports.size()==sent);
        fake_ms+=100; loop(); only_neutral_since(sent); assert(!recovery && !held);
        const size_t recovered=HID().reports.size();
        packet_command(failing); last_ack(failing.op,failing.seq,wireless::USB_FAILED);
        assert(HID().reports.size()==recovered); // Neither press nor position is retried.
        command(wireless::RELEASE,failing.seq+1); only_neutral_since(recovered);
    } else if(test=="absolute_session_reconnect") {
        const auto old=absolute(2); packet_command(old);
        size_t sent=HID().reports.size();
        wireless::Packet open={}; open.op=wireless::OPEN; open.session=456; open.seq=1;
        packet_command(open); last_ack(open.op,open.seq,wireless::OK,456); only_neutral_since(sent);
        sent=HID().reports.size();
        packet_command(old); last_ack(old.op,old.seq,wireless::SEQUENCE);
        assert(HID().reports.size()==sent);
        auto fresh=absolute(2,0,32767); fresh.session=456;
        packet_command(fresh); last_ack(fresh.op,fresh.seq,wireless::OK,456);
        assert(HID().reports.size()==sent+1);
        // Synthetic endpoint session-state loss; a new OPEN is mandatory.
        history=wireless::History();
        sent=HID().reports.size(); packet_command(fresh);
        last_ack(fresh.op,fresh.seq,wireless::SEQUENCE,456);
        assert(HID().reports.size()==sent);
        packet_command(open); last_ack(open.op,open.seq,wireless::OK,456); only_neutral_since(sent);
    } else if(test=="absolute_stale_duplicate") {
        command(wireless::REPORT,2,4);
        const auto p=absolute(3); packet_command(p);
        const uint32_t input_at=last_input;
        const size_t sent=HID().reports.size();
        fake_ms+=1500; loop(); only_neutral_since(sent); assert(!held);
        const size_t released=HID().reports.size();
        packet_command(p); last_ack(p.op,p.seq,wireless::OK);
        assert(HID().reports.size()==released && !held && last_input==input_at);
    } else if(test=="absolute_relative_buttons_wheel") {
        wireless::Packet p={}; p.op=wireless::REPORT; p.session=123; p.seq=2;
        p.data[0]=1; p.data[2]=4; p.data[8]=2; p.data[9]=9; p.data[10]=uint8_t(-7); p.data[11]=1;
        packet_command(p); last_ack(p.op,p.seq,wireless::OK);
        assert((HID().reports[0]==std::vector<uint8_t>{1,1,0,4,0,0,0,0,0}));
        assert((HID().reports[1]==std::vector<uint8_t>{2,2,9,249,1}));
        packet_command(absolute(3,0,0)); assert(HID().reports.size()==3 && held);
        assert((HID().reports.back()==std::vector<uint8_t>{7,0,0,0,0,0,0}));
        command(wireless::RELEASE,4); only_neutral_since(3);
        p.seq=5; memset(p.data,0,12); p.data[11]=255; packet_command(p);
        assert((HID().reports.back()==std::vector<uint8_t>{2,0,0,0,255}));
        assert(!held);
    } else if(test=="relative_short_keyboard" || test=="relative_short_mouse") {
        HID().returns[test=="relative_short_keyboard" ? 1 : 2].push_back(0);
        command(wireless::REPORT,2,4); last_ack(wireless::REPORT,2,wireless::USB_FAILED);
        assert(recovery && !held);
    } else return 2;
}
