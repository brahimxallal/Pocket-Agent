#pragma once

#include <Arduino.h>
#include "USBHID.h"

#if CONFIG_TINYUSB_HID_ENABLED

#define HID_REPORT_ID_ABSMOUSE 7

// Standard TinyUSB 16-bit Absolute Digitizer/Mouse Descriptor (X, Y in [0, 32767])
static const uint8_t abs_mouse_report_descriptor[] = {
    HID_USAGE_PAGE ( HID_USAGE_PAGE_DESKTOP ),
    HID_USAGE      ( HID_USAGE_DESKTOP_MOUSE ),
    HID_COLLECTION ( HID_COLLECTION_APPLICATION ),
        HID_REPORT_ID ( HID_REPORT_ID_ABSMOUSE )
        HID_USAGE      ( HID_USAGE_DESKTOP_POINTER ),
        HID_COLLECTION ( HID_COLLECTION_PHYSICAL ),
            // Position-only collection. The relative mouse alone owns buttons.
            // Retain one padding byte so the report remains six bytes long.
            HID_REPORT_COUNT( 1 ),
            HID_REPORT_SIZE ( 8 ),
            HID_INPUT       ( HID_CONSTANT ),
            // Absolute X, Y in [0, 32767]
            HID_USAGE_PAGE  ( HID_USAGE_PAGE_DESKTOP ),
            HID_USAGE       ( HID_USAGE_DESKTOP_X ),
            HID_USAGE       ( HID_USAGE_DESKTOP_Y ),
            HID_LOGICAL_MIN ( 0 ),
            HID_LOGICAL_MAX_N( 32767, 2 ),
            HID_REPORT_COUNT( 2 ),
            HID_REPORT_SIZE ( 16 ),
            HID_INPUT       ( HID_DATA | HID_VARIABLE | HID_ABSOLUTE ),
            // The relative collection also owns wheel input.
            HID_REPORT_COUNT( 1 ),
            HID_REPORT_SIZE ( 8 ),
            HID_INPUT       ( HID_CONSTANT ),
        HID_COLLECTION_END,
    HID_COLLECTION_END
};

typedef struct TU_ATTR_PACKED {
    uint8_t buttons;
    int16_t x;
    int16_t y;
    int8_t  wheel;
} hid_abs_mouse_report_t;

class USBHIDAbsoluteMouse : public USBHIDDevice {
private:
    USBHID hid;

public:
    USBHIDAbsoluteMouse() : hid() {
        static bool initialized = false;
        if (!initialized) {
            initialized = true;
            hid.addDevice(this, sizeof(abs_mouse_report_descriptor));
        }
    }

    void begin() {
        hid.begin();
    }

    uint16_t _onGetDescriptor(uint8_t *dst) override {
        memcpy(dst, abs_mouse_report_descriptor, sizeof(abs_mouse_report_descriptor));
        return sizeof(abs_mouse_report_descriptor);
    }

    bool move(int16_t x, int16_t y) {
        // No position is retained/replayed by release recovery. Buttons/wheel
        // are descriptor padding; only the relative collection can hold input.
        hid_abs_mouse_report_t report = {
            .buttons = 0,
            .x = x,
            .y = y,
            .wheel = 0
        };
        return hid.SendReport(HID_REPORT_ID_ABSMOUSE, &report, sizeof(report), 10);
    }
};

#endif
