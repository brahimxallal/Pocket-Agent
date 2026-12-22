// Small SH1106 driver for 128x64 panels over the IDF i2c_master API.
// The chip has 132 columns of RAM; a 128-pixel panel shows columns 2..129, so every page
// write starts at column 2. Only the pages that changed since the last flush are sent.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#define SH1106_W 128
#define SH1106_H 64
#define SH1106_PAGES (SH1106_H / 8)

esp_err_t sh1106_init(uint8_t sda, uint8_t scl, uint8_t addr, uint32_t hz, bool flip);
// Send the pages of fb (1024 bytes, page-major, LSB at the top) that differ from the last flush.
esp_err_t sh1106_flush(const uint8_t *fb);
// Forget what the panel shows, so the next flush sends every page (after an I2C error).
void sh1106_invalidate(void);
bool sh1106_ready(void);
