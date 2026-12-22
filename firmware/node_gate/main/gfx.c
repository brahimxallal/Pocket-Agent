#include "gfx.h"
#include <string.h>
#include "font5x7.h"

void gfx_clear(gfx_fb_t *fb) {
    memset(fb->px, 0, sizeof fb->px);
}

void gfx_pixel(gfx_fb_t *fb, int x, int y, bool on) {
    if (x < 0 || y < 0 || x >= SH1106_W || y >= SH1106_H) return;
    uint8_t *b = &fb->px[(y >> 3) * SH1106_W + x];
    if (on) *b |= 1u << (y & 7);
    else *b &= ~(1u << (y & 7));
}

void gfx_fill(gfx_fb_t *fb, int x, int y, int w, int h, bool on) {
    for (int j = y; j < y + h; j++)
        for (int i = x; i < x + w; i++) gfx_pixel(fb, i, j, on);
}

void gfx_frame(gfx_fb_t *fb, int x, int y, int w, int h) {
    gfx_fill(fb, x, y, w, 1, true);
    gfx_fill(fb, x, y + h - 1, w, 1, true);
    gfx_fill(fb, x, y, 1, h, true);
    gfx_fill(fb, x + w - 1, y, 1, h, true);
}

void gfx_round_fill(gfx_fb_t *fb, int x, int y, int w, int h, int r) {
    gfx_fill(fb, x, y, w, h, true);
    if (r * 2 > w) r = w / 2;
    if (r * 2 > h) r = h / 2;
    for (int j = 0; j < r; j++) {
        for (int i = 0; i < r; i++) {
            int dx = r - i, dy = r - j;           // outside the quarter circle: clear the corner pixel
            if (dx * dx + dy * dy <= r * r + r) continue;
            gfx_pixel(fb, x + i, y + j, false);
            gfx_pixel(fb, x + w - 1 - i, y + j, false);
            gfx_pixel(fb, x + i, y + h - 1 - j, false);
            gfx_pixel(fb, x + w - 1 - i, y + h - 1 - j, false);
        }
    }
}

static void glyph(gfx_fb_t *fb, int x, int y, char c, int scale) {
    if (c < FONT_FIRST || c > FONT_LAST) c = '?';
    const uint8_t *g = font5x7[c - FONT_FIRST];
    for (int col = 0; col < FONT_W; col++)
        for (int row = 0; row < FONT_H; row++)
            if (g[col] >> row & 1) gfx_fill(fb, x + col * scale, y + row * scale, scale, scale, true);
}

int gfx_text_width(const char *s, int scale) {
    int n = (int)strlen(s);
    return n ? n * (FONT_W + 1) * scale - scale : 0;
}

int gfx_text(gfx_fb_t *fb, int x, int y, const char *s, int scale) {
    int x0 = x;
    for (; *s; s++) {
        glyph(fb, x, y, *s, scale);
        x += (FONT_W + 1) * scale;
    }
    return x - x0;
}

void gfx_text_center(gfx_fb_t *fb, int y, const char *s, int scale) {
    gfx_text(fb, (SH1106_W - gfx_text_width(s, scale)) / 2, y, s, scale);
}

void gfx_text_right(gfx_fb_t *fb, int y, const char *s, int scale) {
    gfx_text(fb, SH1106_W - gfx_text_width(s, scale), y, s, scale);
}

int gfx_wrap(const char *s, int cols, char lines[][22], int max_lines) {
    if (cols > 21) cols = 21;
    int n = 0;
    while (*s == ' ') s++;
    while (*s && n < max_lines) {
        int len = (int)strlen(s);
        int take = len <= cols ? len : cols;
        if (len > cols) {
            int cut = cols;
            while (cut > 0 && s[cut] != ' ') cut--;
            if (cut > cols / 2) take = cut;     // break at a space unless it wastes half the line
        }
        memcpy(lines[n], s, take);
        lines[n][take] = 0;
        s += take;
        while (*s == ' ') s++;
        n++;
    }
    if (*s && n > 0) {                          // more text than room: mark the cut
        char *last = lines[n - 1];
        int l = (int)strlen(last);
        if (l > cols - 2) l = cols - 2;
        last[l] = '.';
        last[l + 1] = '.';
        last[l + 2] = 0;
    }
    return n;
}
