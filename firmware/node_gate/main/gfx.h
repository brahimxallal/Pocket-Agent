// 128x64 one-bit framebuffer in SH1106 page order, with text in the 5x7 font at any whole scale.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "sh1106.h"

typedef struct {
    uint8_t px[SH1106_PAGES * SH1106_W];
} gfx_fb_t;

void gfx_clear(gfx_fb_t *fb);
void gfx_pixel(gfx_fb_t *fb, int x, int y, bool on);
void gfx_fill(gfx_fb_t *fb, int x, int y, int w, int h, bool on);
void gfx_frame(gfx_fb_t *fb, int x, int y, int w, int h);
void gfx_round_fill(gfx_fb_t *fb, int x, int y, int w, int h, int r);
// Draw text with its top-left at (x, y); scale 1 is 6 px per character. Returns the width drawn.
int gfx_text(gfx_fb_t *fb, int x, int y, const char *s, int scale);
int gfx_text_width(const char *s, int scale);
void gfx_text_center(gfx_fb_t *fb, int y, const char *s, int scale);
void gfx_text_right(gfx_fb_t *fb, int y, const char *s, int scale);
// Split s into at most max_lines lines of at most cols characters, breaking at spaces where it can.
// If the text doesn't fit, the last line ends in "..". Returns the number of lines written.
int gfx_wrap(const char *s, int cols, char lines[][22], int max_lines);
