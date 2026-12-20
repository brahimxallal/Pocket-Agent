"""Summarize an S3 D7 USB trace locally and validate complete baseline JPEG scans."""

import json
import struct
from pathlib import Path

from .jpeg_evidence import count_mcus


def analyze(raw):
    pos = errors = ends = packets = 0
    payload = bytearray()
    while pos < len(raw):
        if len(raw) - pos < 4:
            raise ValueError("Truncated packet record")
        size, status, reserved = struct.unpack_from("<HBB", raw, pos)
        pos += 4
        if reserved or pos + size > len(raw):
            raise ValueError("Invalid packet record")
        packet = raw[pos : pos + size]
        pos += size
        packets += 1
        if len(packet) < 2 or not 2 <= packet[0] <= len(packet):
            errors += 1
            continue
        ends += bool(packet[1] & 2)
        errors += bool(status or packet[1] & 0x40)
        payload.extend(packet[packet[0] :])
    samples = []
    # The bounded dump may start/end mid-frame. Reject partial or damaged
    # scans using a complete Huffman/MCU pass before calling a sample valid.
    start = payload.find(b"\xff\xd8")
    while start >= 0:
        end = payload.find(b"\xff\xd9", start + 2)
        if end < 0:
            break
        another = payload.find(b"\xff\xd8", start + 2, end)
        if another >= 0:
            start = another
            continue
        packet = bytes(payload[start : end + 2])
        try:
            info = count_mcus(packet)
        except (IndexError, KeyError, ValueError) as exc:
            info = {"parse_error": str(exc)}
        samples.append((info, packet))
        start = payload.find(b"\xff\xd8", end + 2)
    summary = {
        "records": packets,
        "uvc_errors": errors,
        "eof": ends,
        "payload_bytes": len(payload),
        "soi_markers": payload.count(b"\xff\xd8"),
        "eoi_markers": payload.count(b"\xff\xd9"),
        "samples": [dict(bytes=len(p), **info) for info, p in samples],
    }
    return summary, samples


def main():
    from argparse import ArgumentParser

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    args = parser.parse_args()
    summary, samples = analyze(args.trace.read_bytes())
    for i, (info, data) in enumerate(samples):
        if "encoded_mcus" in info:
            args.trace.with_name(f"{args.trace.stem}-sample-{i}.jpg").write_bytes(data)
    args.trace.with_suffix(".json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
