"""Local OCR benchmark; no capture, input, network requests, or image persistence.

The synthetic size comparison did not transfer to a real captured frame and
must not be used to pick a detector size. It remains a fixture diagnostic only.
--image reads only the supplied local image; output contains counts/times only.

Run from the checkout: python -B tests/benchmark_textreader.py
Reports warm-engine inference separately from unchanged-image cache checks.
Other processes may contend for CPU; these measurements do not isolate load.
"""

import argparse
from collections import Counter
import json
import os
import socket
import statistics
import sys
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from agent_kit.textreader import TextReader, _FastDetector  # noqa: E402


def _no_network(*args, **kwargs):
    raise RuntimeError("local OCR benchmark forbids network connections")


def _milliseconds(call):
    start = perf_counter()
    result = call()
    return round((perf_counter() - start) * 1000, 3), result


class Meter:
    def __init__(self):
        self.backend = _FastDetector()
        self.calls = 0
        self.pixels = 0

    def __call__(self, image):
        self.calls += 1
        self.pixels += image.width * image.height
        return self.backend(image)


def benchmark():
    meter = Meter()
    reader = TextReader(lambda: meter)
    full = Image.new("RGB", (1920, 1080), "white")
    draw = ImageDraw.Draw(full)
    font = ImageFont.load_default(size=18)
    for column in range(3):
        for row in range(35):
            draw.text((20 + column * 640, 8 + row * 30),
                      f"Panel {column + 1} row {row + 1:02d} ready", font=font, fill="black")
    full_ms, full_lines = _milliseconds(lambda: reader.read(full, binding="full"))
    full_same_ms, _ = _milliseconds(lambda: reader.read(full, binding="full"))

    roi = (64, 64, 600, 160)
    image = Image.new("RGB", (1920, 1080), "white")
    draw = ImageDraw.Draw(image)
    for row in range(6):
        draw.text((roi[0] + 12, roi[1] + 6 + row * 24), f"Status line {row + 1} READY",
                  font=font, fill="black")

    # The backend is warm; distinct bindings force genuine inference on each
    # sample. Each unchanged check immediately follows its corresponding read.
    warm_ms, unchanged_ms, region_counts = [], [], []
    unchanged_calls = 0
    for sample in range(5):
        elapsed, lines = _milliseconds(lambda: reader.read(image, roi=roi, binding=sample))
        warm_ms.append(elapsed)
        region_counts.append(len(lines))
        before = meter.calls
        elapsed, same = _milliseconds(lambda: reader.read(image, roi=roi, binding=sample))
        unchanged_ms.append(elapsed)
        unchanged_calls += meter.calls - before
        assert same == lines
    warm = statistics.median(warm_ms)
    unchanged = statistics.median(unchanged_ms)
    assert min(region_counts) == max(region_counts) == 6, region_counts
    assert unchanged_calls == 0
    return {
        "logical_cpus": os.cpu_count(),
        "load_caveat": "Shared machine; other helpers/tests may contend for CPU; load not isolated.",
        "backend": "Existing local ONNX CPU models; classifier off; max-side 1920; stride-32 padding",
        "full_1920x1080_lines": len(full_lines),
        "full_first_read_ms_includes_model_load": full_ms,
        "full_unchanged_ms": full_same_ms,
        "region": list(roi),
        "region_lines": region_counts,
        "region_warm_inference_ms": warm_ms,
        "region_warm_median_ms": warm,
        "region_unchanged_ms": unchanged_ms,
        "region_unchanged_median_ms": unchanged,
        "region_unchanged_detector_calls": unchanged_calls,
        "unchanged_fraction_of_cold_inference": round(unchanged / warm, 5),
        "T4_warm_at_most_400ms_all_samples": max(warm_ms) <= 400,
        "T4_unchanged_at_most_15_percent": unchanged <= 0.15 * warm,
    }


def resolution_cases():
    """Generated 1080p terminal/overview panels; only Pillow's bundled font."""
    for theme in ("dark", "light"):
        background, foreground = ("#16181b", "#eeeeee") if theme == "dark" else ("white", "#101010")
        for size in (13, 14, 15, 16):
            font = ImageFont.load_default(size=size)
            for count in (6, 40, 120):
                image = Image.new("RGB", (1920, 1080), background)
                draw = ImageDraw.Draw(image)
                expected = []
                for index in range(count):
                    text = f"Row {index + 1:03d} Memory Ready"
                    expected.append(text)
                    column, row = divmod(index, 40)
                    draw.text((24 + column * 630, 24 + row * 25),
                              text, font=font, fill=foreground)
                yield f"{theme}-{size}px-{count}lines", image, expected
        image = Image.new("RGB", (1920, 1080), background)
        draw = ImageDraw.Draw(image)
        labels = [(780, 100, "Terminal", 32), (800, 250, "Console", 24),
                  (760, 310, "Launch terminal", 13), (250, 650, "Files", 16),
                  (780, 650, "Settings", 14), (1300, 650, "System Monitor", 15)]
        for x, y, text, size in labels:
            draw.text((x, y), text, font=ImageFont.load_default(size=size), fill=foreground)
        yield f"{theme}-overview", image, [text for _, _, text, _ in labels]


def exact_recall(detections, expected):
    found = {d.text for d in detections}
    return sum(text in found for text in expected) / len(expected)


def resolution_benchmark(repeats=2):
    """Synthetic diagnostic only; never select a detector size from it."""
    cases = list(resolution_cases())
    records = []
    try:
        for limit in (1920, 1600, 1280, 960):
            backend = _FastDetector()
            backend._engine.cfg.Det.limit_side_len = limit
            reader = TextReader(lambda backend=backend: backend)
            with Image.new("RGB", (320, 96), "white") as warm:
                ImageDraw.Draw(warm).text((16, 16), "Warm model", fill="black",
                                         font=ImageFont.load_default(size=16))
                reader.read(warm, binding="warm")
            rows = []
            for name, image, expected in cases:
                samples = []
                for sample in range(repeats):
                    elapsed, detections = _milliseconds(
                        lambda reader=reader: reader.read(image, binding=(name, sample)))
                    samples.append(elapsed)
                recalled = {d.text for d in detections} & set(expected)
                rows.append({"case": name, "ms": round(statistics.median(samples), 3),
                             "matched": len(recalled), "expected": len(expected),
                             "exact_recall": round(exact_recall(detections, expected), 4)})
            records.append({"limit_side_len": limit, "cases": rows,
                            "total_ms": round(sum(row["ms"] for row in rows), 3)})
            # Drop model references before constructing another engine.
            del reader, backend
        return {"measurement": "PC, synthetic; rerun locally on phone for phone figures",
                "threads": os.environ.get("POCKET_OCR_THREADS", "unset (runtime default)"),
                "repeats": repeats, "models": "existing local ONNX CPU; no network",
                "records": records,
                "limitation": "The synthetic size comparison did not transfer to a real frame "
                              "and must not be used to pick a detector size."}
    finally:
        for _, image, _ in cases:
            image.close()


def _expected_lines(value):
    try:
        lines = json.loads(value)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("expected a JSON list of strings") from None
    if not isinstance(lines, list) or any(not isinstance(line, str) for line in lines):
        raise argparse.ArgumentTypeError("expected a JSON list of strings")
    return lines


def image_benchmark(path, *, expected=None, repeats=2, limits=(1920,)):
    """Read the supplied local file; never return its path, text or pixels."""
    from agent_kit.perception import MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS

    records = []
    with Image.open(path) as source:
        if (max(source.size) > MAX_IMAGE_DIMENSION
                or source.width * source.height > MAX_IMAGE_PIXELS):
            raise ValueError("image exceeds the reader limits")
        image = source.convert("RGB")
    try:
        for limit in limits:
            backend = _FastDetector()
            backend._engine.cfg.Det.limit_side_len = limit
            reader = TextReader(lambda backend=backend: backend)
            with Image.new("RGB", (320, 96), "white") as warm:
                ImageDraw.Draw(warm).text((16, 16), "Warm model", fill="black",
                                         font=ImageFont.load_default(size=16))
                reader.read(warm, binding="warm")
            samples, counts = [], []
            matches = [] if expected is not None else None
            for sample in range(repeats):
                elapsed, detections = _milliseconds(
                    lambda reader=reader: reader.read(image, binding=(limit, sample)))
                samples.append(elapsed)
                counts.append(len(detections))
                if matches is not None:
                    found = Counter(d.text for d in detections)
                    matches.append(sum((Counter(expected) & found).values()))
            records.append({"limit_side_len": limit, "lines_read": counts,
                            "exact_matches": matches, "read_ms": samples,
                            "median_ms": round(statistics.median(samples), 3)})
            del reader, backend
        return {"measurement": "local supplied image; controller timing",
                "threads": os.environ.get("POCKET_OCR_THREADS", "unset (runtime default)"),
                "repeats": repeats, "expected_lines": len(expected) if expected is not None else None,
                "warm_models": True, "cold_frame_cache": True, "records": records}
    finally:
        image.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", action="store_true",
                        help="compare 1920/1600/1280/960; synthetic results cannot select a size")
    parser.add_argument("--image", type=Path, help="read one local image instead of generated panels")
    parser.add_argument("--expected", type=_expected_lines, help="JSON list of exact whole lines")
    parser.add_argument("--repeats", type=int, choices=range(1, 11), default=2)
    args = parser.parse_args(argv)
    if args.expected is not None and args.image is None:
        parser.error("--expected requires --image")
    if args.image is not None:
        try:
            result = image_benchmark(args.image, expected=args.expected, repeats=args.repeats,
                                     limits=(1920, 1600, 1280, 960) if args.sizes else (1920,))
        except (OSError, ValueError):
            parser.error("local image benchmark failed; check the image and OCR configuration")
    else:
        result = resolution_benchmark(args.repeats) if args.sizes else benchmark()
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    socket.socket.connect = _no_network
    socket.socket.connect_ex = _no_network
    socket.create_connection = _no_network
    socket.getaddrinfo = _no_network
    raise SystemExit(main())
