// Read a JPEG's size from its frame header (SOF0/1/2), before the scan data. Under the D7 hook
// the UVC driver still believes the stream is 640x480, so the JPEG itself is the only truth.
// Ported from V1's jpeg_geometry.h.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

static inline bool pv3_jpeg_geometry(const uint8_t *p, size_t size, unsigned *width, unsigned *height) {
    if (size < 4 || p[0] != 0xff || p[1] != 0xd8) return false;
    size_t at = 2;
    while (at < size && p[at] == 0xff) {
        while (at < size && p[at] == 0xff) ++at;
        if (at >= size) break;
        uint8_t marker = p[at++];
        if (marker == 0xda || marker == 0xd9 || size - at < 2) break;
        size_t n = ((size_t)p[at] << 8) | p[at + 1];
        if (n < 2 || n > size - at) return false;
        if (marker == 0xc0 || marker == 0xc1 || marker == 0xc2) {
            if (n < 8) return false;
            *height = ((unsigned)p[at + 3] << 8) | p[at + 4];
            *width = ((unsigned)p[at + 5] << 8) | p[at + 6];
            return *width && *height;
        }
        at += n;
    }
    return false;
}

// A complete JPEG ends with EOI. A frame torn by a dropped isochronous packet usually doesn't.
static inline bool pv3_jpeg_complete(const uint8_t *p, size_t size) {
    return size >= 4 && p[size - 2] == 0xff && p[size - 1] == 0xd9;
}
