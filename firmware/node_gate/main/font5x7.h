// Classic 5x7 font, printable ASCII 0x20..0x7E. Each glyph is 5 columns, bit 0 at the top;
// g, j, p, q and y drop one row below the baseline into bit 7, so a cell is 5x8.
#pragma once
#include <stdint.h>

#define FONT_W 5
#define FONT_H 8
#define FONT_FIRST 0x20
#define FONT_LAST 0x7E

extern const uint8_t font5x7[FONT_LAST - FONT_FIRST + 1][FONT_W];
