#include "sh1106.h"
#include <string.h>
#include "driver/i2c_master.h"
#include "esp_log.h"

static const char *TAG = "sh1106";

#define COL_OFFSET 2
#define XFER_MS 30

static i2c_master_bus_handle_t s_bus;
static i2c_master_dev_handle_t s_dev;
static uint8_t s_shown[SH1106_PAGES][SH1106_W];
static bool s_valid[SH1106_PAGES];
static bool s_ready;

static esp_err_t cmds(const uint8_t *c, size_t n) {
    uint8_t buf[24];
    if (n + 1 > sizeof buf) return ESP_ERR_INVALID_SIZE;
    buf[0] = 0x00;                              // control byte: a run of commands
    memcpy(buf + 1, c, n);
    return i2c_master_transmit(s_dev, buf, n + 1, XFER_MS);
}

esp_err_t sh1106_init(uint8_t sda, uint8_t scl, uint8_t addr, uint32_t hz, bool flip) {
    if (!s_bus) {
        i2c_master_bus_config_t bc = {
            .i2c_port = -1,
            .sda_io_num = sda,
            .scl_io_num = scl,
            .clk_source = I2C_CLK_SRC_DEFAULT,
            .glitch_ignore_cnt = 7,
            .flags.enable_internal_pullup = true,   // most OLED boards carry their own 4.7k too
        };
        esp_err_t e = i2c_new_master_bus(&bc, &s_bus);
        if (e != ESP_OK) return e;
        i2c_device_config_t dc = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = addr,
            .scl_speed_hz = hz,
        };
        e = i2c_master_bus_add_device(s_bus, &dc, &s_dev);
        if (e != ESP_OK) return e;
    }
    s_ready = false;
    if (i2c_master_probe(s_bus, addr, XFER_MS) != ESP_OK) return ESP_ERR_NOT_FOUND;
    const uint8_t seq[] = {
        0xAE,                   // display off
        0xD5, 0x80,             // clock divide / oscillator
        0xA8, 0x3F,             // multiplex 64
        0xD3, 0x00,             // display offset 0
        0x40,                   // start line 0
        0xAD, 0x8B,             // DC-DC on
        flip ? 0xA0 : 0xA1,     // segment remap
        flip ? 0xC0 : 0xC8,     // COM scan direction
        0xDA, 0x12,             // COM pins
        0x81, 0xCF,             // contrast
        0xD9, 0x1F,             // pre-charge
        0xDB, 0x40,             // VCOM deselect
        0x32,                   // pump voltage 8.0 V
        0xA4,                   // show RAM
        0xA6,                   // not inverted
    };
    esp_err_t e = cmds(seq, sizeof seq);
    if (e != ESP_OK) return e;
    sh1106_invalidate();
    static const uint8_t zero[SH1106_W * SH1106_PAGES];
    s_ready = true;
    e = sh1106_flush(zero);                     // RAM holds noise after power-up
    if (e != ESP_OK) { s_ready = false; return e; }
    const uint8_t on = 0xAF;
    e = cmds(&on, 1);
    if (e != ESP_OK) s_ready = false;
    else ESP_LOGI(TAG, "panel up at 0x%02X", addr);
    return e;
}

void sh1106_invalidate(void) {
    memset(s_valid, 0, sizeof s_valid);
}

bool sh1106_ready(void) {
    return s_ready;
}

esp_err_t sh1106_flush(const uint8_t *fb) {
    if (!s_ready) return ESP_ERR_INVALID_STATE;
    static uint8_t buf[1 + SH1106_W];
    for (int p = 0; p < SH1106_PAGES; p++) {
        const uint8_t *row = fb + p * SH1106_W;
        if (s_valid[p] && !memcmp(row, s_shown[p], SH1106_W)) continue;
        const uint8_t addr[] = {(uint8_t)(0xB0 | p), (uint8_t)(0x00 | (COL_OFFSET & 0x0F)),
                                (uint8_t)(0x10 | (COL_OFFSET >> 4))};
        esp_err_t e = cmds(addr, sizeof addr);
        if (e == ESP_OK) {
            buf[0] = 0x40;                      // control byte: a run of data
            memcpy(buf + 1, row, SH1106_W);
            e = i2c_master_transmit(s_dev, buf, sizeof buf, XFER_MS);
        }
        if (e != ESP_OK) {
            s_ready = false;                    // the caller re-inits later; the panel may be unplugged
            sh1106_invalidate();
            return e;
        }
        memcpy(s_shown[p], row, SH1106_W);
        s_valid[p] = true;
    }
    return ESP_OK;
}
