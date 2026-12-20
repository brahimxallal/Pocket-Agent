#include <Arduino.h>
#include <HID.h>
#include "wireless_wire.h"
#ifndef WK_UART_BAUD
#define WK_UART_BAUD 38400
#endif

// Keyboard, relative mouse, and position-only absolute mouse descriptors.
static const uint8_t descriptor[] PROGMEM = {
    0x05,0x01,0x09,0x06,0xa1,0x01,0x85,0x01,
    0x05,0x07,0x19,0xe0,0x29,0xe7,0x15,0x00,0x25,0x01,
    0x75,0x01,0x95,0x08,0x81,0x02,0x75,0x08,0x95,0x01,0x81,0x03,
    0x75,0x08,0x95,0x06,0x15,0x00,0x25,0x73,0x05,0x07,
    0x19,0x00,0x29,0x73,0x81,0x00,0xc0,
    0x05,0x01,0x09,0x02,0xa1,0x01,0x85,0x02,0x09,0x01,0xa1,0x00,
    0x05,0x09,0x19,0x01,0x29,0x03,0x15,0x00,0x25,0x01,
    0x95,0x03,0x75,0x01,0x81,0x02,0x95,0x01,0x75,0x05,0x81,0x03,
    0x05,0x01,0x09,0x30,0x09,0x31,0x09,0x38,0x15,0x81,0x25,0x7f,
    0x75,0x08,0x95,0x03,0x81,0x06,0xc0,0xc0,
    0x05,0x01,0x09,0x02,0xa1,0x01,0x85,0x07,0x09,0x01,0xa1,0x00,
    0x95,0x01,0x75,0x08,0x81,0x01, // Constant button padding.
    0x05,0x01,0x09,0x30,0x09,0x31,0x15,0x00,0x26,0xff,0x7f,
    0x95,0x02,0x75,0x10,0x81,0x02, // Absolute X/Y, 0..32767.
    0x95,0x01,0x75,0x08,0x81,0x01,0xc0,0xc0 // Constant wheel padding.
};
static HIDSubDescriptor node(descriptor,sizeof(descriptor));
// Arduino attaches USB before setup(); descriptors must be registered earlier.
struct RegisterHid { RegisterHid() { HID().AppendDescriptor(&node); } };
static RegisterHid register_hid;
static wireless::Parser parser;
static wireless::History history;
static bool recovery=true, was_usb=false, held=false;
static uint32_t last_input=0, last_recovery=0;
static const uint32_t WATCHDOG_MS=1500;

static bool send_report(const uint8_t *p) {
    if(!USBDevice.configured()) return false;
    const int keyboard=HID().SendReport(1,p,8);
    const int mouse=HID().SendReport(2,p+8,4);
    return keyboard==9 && mouse==5;
}
static bool send_absolute(const uint8_t *p) {
    if(!USBDevice.configured()) return false;
    const uint16_t x=wireless::get16(p), y=wireless::get16(p+2);
    const uint8_t report[6]={0,uint8_t(x),uint8_t(x>>8),uint8_t(y),uint8_t(y>>8),0};
    return HID().SendReport(7,report,sizeof(report))==7;
}
static void neutral() {
    const uint8_t zeros[12]={};
    held=false;
    recovery=!send_report(zeros);
}
static void reply(const wireless::Packet &p,uint8_t status) {
    wireless::Packet ack={}; ack.op=p.op|0x80; ack.session=p.session; ack.seq=p.seq; ack.data[0]=status;
    if(p.op==wireless::OPEN && status==wireless::OK) {
        ack.data[1]=wireless::ABSOLUTE_REVISION; ack.data[2]=wireless::ABSOLUTE_SUPPORT;
    }
    uint8_t bytes[wireless::SIZE]; wireless::encode(ack,bytes); Serial1.write(bytes,sizeof(bytes));
}
void setup() {
    // 38400 is accurate at 8 MHz, unlike 115200 (large baud error on this MCU).
    Serial1.begin(WK_UART_BAUD);
}
void loop() {
    const uint32_t now=millis();
    const bool usb=USBDevice.configured();
    if(usb!=was_usb) { recovery=true; held=false; was_usb=usb; }
    if(held && uint32_t(now-last_input)>=WATCHDOG_MS) neutral();
    if(recovery && uint32_t(now-last_recovery)>=50) { last_recovery=now; neutral(); }
    // Bounded drain; watchdog runs between batches even under UART flooding.
    for(unsigned i=0;i<56 && Serial1.available();i++) {
        wireless::Packet p={};
        if(!parser.feed(uint8_t(Serial1.read()),millis(),p)) continue;
        const wireless::Decision decision=history.inspect(p);
        if(decision==wireless::DUPLICATE) { reply(p,history.result); continue; }
        if(decision==wireless::REJECT) { reply(p,wireless::SEQUENCE); continue; }
        uint8_t status=wireless::BAD;
        if(p.op==wireless::OPEN || p.op==wireless::RELEASE) {
            neutral(); status=recovery ? wireless::USB_FAILED : wireless::OK;
        } else if(p.op==wireless::REPORT && wireless::valid_report(p.data)) {
            if(!recovery && send_report(p.data)) {
                status=wireless::OK; last_input=millis(); held=p.data[0] || p.data[8];
                for(unsigned k=2;k<8;k++) held=held || p.data[k];
            } else { recovery=true; held=false; status=wireless::USB_FAILED; }
        } else if(p.op==wireless::ABSOLUTE && wireless::valid_absolute(p.data,sizeof(p.data))) {
            if(!recovery && send_absolute(p.data)) {
                status=wireless::OK; last_input=millis();
            } else { recovery=true; held=false; status=wireless::USB_FAILED; }
        }
        history.remember(p,status); reply(p,status);
    }
}
