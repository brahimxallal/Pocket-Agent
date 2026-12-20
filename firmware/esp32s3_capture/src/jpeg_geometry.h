#pragma once
#include <cstdint>
#include <cstddef>

// Read dimensions from the encoded JPEG before the entropy-coded scan.
inline bool jpeg_geometry(const uint8_t *p, size_t size, unsigned& width, unsigned& height) {
    if (size < 4 || p[0] != 0xff || p[1] != 0xd8) return false;
    size_t at = 2;
    while (at < size && p[at] == 0xff) {
        while (at < size && p[at] == 0xff) ++at;
        if (at >= size) break;
        uint8_t marker = p[at++];
        if (marker == 0xda || marker == 0xd9 || size-at < 2) break;
        size_t n = (size_t(p[at]) << 8) | p[at+1];
        if (n < 2 || n > size-at) return false;
        if (marker == 0xc0 || marker == 0xc1 || marker == 0xc2) {
            if (n < 8) return false;
            height = (unsigned(p[at+3]) << 8) | p[at+4];
            width = (unsigned(p[at+5]) << 8) | p[at+6];
            return width && height;
        }
        at += n;
    }
    return false;
}
