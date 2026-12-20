"""Count complete baseline JPEG MCUs, including any beyond the SOF dimensions."""

import math


def count_mcus(jpeg):
    if jpeg[:2] != b"\xff\xd8":
        raise ValueError("Not a JPEG")
    tables = {}
    components = {}
    pos = 2
    while pos < len(jpeg):
        if jpeg[pos] != 255:
            raise ValueError("Invalid marker")
        while jpeg[pos] == 255:
            pos += 1
        marker = jpeg[pos]
        size = int.from_bytes(jpeg[pos + 1 : pos + 3], "big")
        if size < 2 or pos + 1 + size > len(jpeg):
            raise ValueError("Bad segment length")
        seg = jpeg[pos + 3 : pos + 1 + size]
        pos += size + 1
        if marker == 0xC0:
            height, width = (
                int.from_bytes(seg[1:3], "big"),
                int.from_bytes(seg[3:5], "big"),
            )
            components = {
                seg[j]: (seg[j + 1] >> 4, seg[j + 1] & 15)
                for j in range(6, len(seg), 3)
            }
        if marker == 0xC4:
            idx = 0
            while idx < len(seg):
                key = seg[idx]
                counts = seg[idx + 1 : idx + 17]
                idx += 17
                code = 0
                table = {}
                for length, count in enumerate(counts, 1):
                    for _ in range(count):
                        table[length, code] = seg[idx]
                        idx += 1
                        code += 1
                    code <<= 1
                tables[key] = table
        if marker == 0xDA:
            if (
                not components
                or seg[0] != len(components)
                or seg[0] < 2
                or seg[-3:] != b"\x00\x3f\x00"
            ):
                raise ValueError("Expected one interleaved baseline scan")
            blocks = []
            for j in range(1, 1 + 2 * seg[0], 2):
                h, v = components[seg[j]]
                t = seg[j + 1]
                blocks += [(t >> 4, 0x10 | (t & 15))] * (h * v)
            break
    else:
        raise ValueError("No scan")
    if any(k not in tables for pair in blocks for k in pair):
        # MJPEG streams may omit the standard Huffman tables. Obtain those from
        # a standard baseline JPEG emitted by the local OpenCV encoder.
        import cv2
        import numpy as np

        standard = cv2.imencode(".jpg", np.zeros((16, 16, 3), np.uint8))[1].tobytes()
        i = 2
        segments = []
        while standard[i : i + 2] != b"\xff\xda":
            n = int.from_bytes(standard[i + 2 : i + 4], "big")
            if standard[i + 1] == 0xC4:
                missing = standard[i + 4] not in tables
                if missing:
                    segments.append(standard[i : i + 2 + n])
            i += 2 + n
        if not segments:
            raise ValueError("Missing nonstandard Huffman table")
        return count_mcus(jpeg[:2] + b"".join(segments) + jpeg[2:])
    chunks = [bytearray()]
    while pos < len(jpeg):
        byte = jpeg[pos]
        pos += 1
        if byte != 255:
            chunks[-1].append(byte)
            continue
        while pos < len(jpeg) and jpeg[pos] == 255:
            pos += 1
        if pos >= len(jpeg):
            raise ValueError("Truncated entropy")
        marker = jpeg[pos]
        pos += 1
        if marker == 0:
            chunks[-1].append(255)
        elif 0xD0 <= marker <= 0xD7:
            chunks.append(bytearray())
        elif marker == 0xD9:
            break
        else:
            raise ValueError("Unexpected marker within scan")
    else:
        raise ValueError("No end of image")
    total = 0
    for chunk in chunks:
        bits = "".join(format(v, "08b") for v in chunk)
        cursor = 0

        def symbol(table):
            nonlocal cursor
            code = 0
            for n in range(1, 17):
                if cursor >= len(bits):
                    raise ValueError("Truncated Huffman code")
                code = (code << 1) | (bits[cursor] == "1")
                cursor += 1
                if (n, code) in table:
                    return table[n, code]
            raise ValueError("Invalid Huffman code")

        while cursor < len(bits):
            if len(bits) - cursor <= 7 and "0" not in bits[cursor:]:
                break
            for dc, ac in blocks:
                dc_length = symbol(tables[dc])
                cursor += dc_length
                coefficient = 1
                while coefficient < 64:
                    value = symbol(tables[ac])
                    if value == 0:
                        break
                    coefficient += 1 + (value >> 4)
                    cursor += value & 15
                    if coefficient > 64:
                        raise ValueError("Invalid AC run")
                if cursor > len(bits):
                    raise ValueError("Truncated amplitude")
            total += 1
    mw = 8 * max(h for h, v in components.values())
    mh = 8 * max(v for h, v in components.values())

    def expected(w, h):
        return math.ceil(w / mw) * math.ceil(h / mh)

    return dict(
        header=[width, height],
        mcu=[mw, mh],
        encoded_mcus=total,
        expected_vga=expected(640, 480),
        expected_hd=expected(1280, 720),
    )
