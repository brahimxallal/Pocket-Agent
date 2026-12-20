"""Compare original/current frame paths using generated JPEGs, never a device.

Run with --baseline-root pointing to the retained source-only before snapshot.
The source modules are imported, but Device is never constructed. No sockets,
credentials, private images, model inference or controller startup are used.
"""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import math
from pathlib import Path
import platform
import random
import statistics
import sys
import time

from PIL import Image, ImageDraw, __version__ as pillow_version

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class FrameDevice:
    def __init__(self, image, size):
        self.image, self.size, self.sequence = image, size, 0
        self.calls = {"status": 0, "frame": 0}

    def request(self, method, path, body=b""):
        if method == "GET" and path == "/status":
            self.calls["status"] += 1
            return {"boot_id": "b" * 32, "killed": False, "control_connected": False,
                    "video": {"streaming": True, "width": self.size[0], "height": self.size[1]}}, {}, b""
        if method == "GET" and path.startswith("/frame?"):
            self.calls["frame"] += 1
            self.sequence += 1
            return None, {"x-frame-id": str(self.sequence), "x-frame-age-ms": "1",
                          "x-boot-id": "b" * 32}, self.image
        raise AssertionError("Only synthetic status/frame reads are supported")


def make_jpeg(size, kind, *, seed):
    width, height = size
    if kind == "detail":
        grid = (max(1, width // 8), max(1, height // 8))
        image = Image.frombytes("RGB", grid, random.Random(seed).randbytes(grid[0] * grid[1] * 3))
        image = image.resize(size, Image.Resampling.NEAREST)
    else:
        image = Image.new("RGB", size, "#eeeeee")
        draw = ImageDraw.Draw(image)
        for row in range(12):
            y = row * height // 12
            draw.rectangle((12, y, width - 12, min(height - 1, y + height // 16)), fill="#d0d8e0")
            draw.text((20, y + 3), f"Synthetic panel {row}: input, status, save", fill="black")
    output = io.BytesIO()
    image.save(output, "JPEG", quality=85)
    data = output.getvalue()
    if len(data) > 512 * 1024:
        raise ValueError("Synthetic JPEG exceeds the existing frame limit")
    return data


def load_types(root, label):
    loaded = []
    for package, filename, name in (("wireless_kvm", "bridge", "Bridge"),
                                    ("agent_kit", "wireless_client", "WirelessAgentClient")):
        module_name = f"{package}._frame_benchmark_{label}_{filename}"
        spec = importlib.util.spec_from_file_location(module_name, root / package / f"{filename}.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        loaded.append(getattr(module, name))
    return tuple(loaded)


def summarize(samples):
    ordered = sorted(samples)
    return {"median_ms": statistics.median(ordered), "p95_ms": ordered[math.ceil(.95 * len(ordered)) - 1]}


def run_case(before, after, *, size, kind, iterations, warmup, seed):
    jpeg = make_jpeg(size, kind, seed=seed)
    result = {"size": list(size), "kind": kind, "jpeg_bytes": len(jpeg),
              "jpeg_sha256": hashlib.sha256(jpeg).hexdigest(), "output_equivalent": True}
    for stage in ("frame_conversion", "adapter_screenshot"):
        devices = [FrameDevice(jpeg, size), FrameDevice(jpeg, size)]
        bridges = [types[0](device) for types, device in zip((before, after), devices)]
        clients = [types[1](bridge, layout="fr") for types, bridge in zip((before, after), bridges)]

        def capture(index):
            if stage == "adapter_screenshot":
                return clients[index].screenshot()
            if index == 0:
                bridges[index].screenshot()
                return base64.b64decode(bridges[index].screenshot()["data"], validate=True)
            bridges[index].screenshot(raw=True)
            return bridges[index].screenshot(raw=True)["data"]

        samples = [[], []]
        for iteration in range(warmup + iterations):
            outputs = [None, None]
            for index in ((0, 1) if iteration % 2 == 0 else (1, 0)):
                started = time.perf_counter_ns()
                outputs[index] = capture(index)
                elapsed = (time.perf_counter_ns() - started) / 1_000_000
                if iteration >= warmup:
                    samples[index].append(elapsed)
            if stage == "adapter_screenshot":
                keys = ("data", "mime", "image_w", "image_h", "screen_w", "screen_h", "roi",
                        "freshness", "source_generation", "source_seq", "source_mode", "source_age_basis")
                assert all(getattr(outputs[0], key) == getattr(outputs[1], key) for key in keys)
            else:
                assert outputs[0] == outputs[1] == jpeg
        result[stage] = {"samples_per_variant": iterations, "before": summarize(samples[0]),
                         "after": summarize(samples[1])}
        medians = result[stage]
        medians["median_reduction_ms"] = medians["before"]["median_ms"] - medians["after"]["median_ms"]
        if stage == "adapter_screenshot":
            expected = {"status": warmup + iterations, "frame": 2 * (warmup + iterations)}
            assert devices[0].calls == devices[1].calls == expected
    result["requests_per_adapter_capture"] = {"status": 1, "frame": 2}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=20)
    parser.add_argument("--warmup", type=int, default=3)
    args = parser.parse_args(argv)
    if not 2 <= args.iterations <= 1000 or not 0 <= args.warmup <= 100:
        parser.error("Use 2..1000 iterations and 0..100 warmup pairs")
    before, after = load_types(args.baseline_root.resolve(), "before"), load_types(ROOT, "after")
    source_files = ("wireless_kvm/bridge.py", "agent_kit/wireless_client.py")
    result = {"timestamp_utc": datetime.now(timezone.utc).isoformat(), "python": platform.python_version(),
              "pillow": pillow_version, "seed": 20261111, "iterations": args.iterations, "warmup": args.warmup,
              "baseline_root": str(args.baseline_root), "method": "alternating paired fake-transport captures",
              "limits": "No network, hardware, OCR, grounding or Codex time; CPU wall-clock microbenchmark.",
              "source_sha256": {label: {path: hashlib.sha256((root / path).read_bytes()).hexdigest()
                                         for path in source_files}
                                for label, root in (("before", args.baseline_root), ("after", ROOT))},
              "cases": []}
    for size in ((1280, 720), (1920, 1080)):
        for kind in ("ui", "detail"):
            result["cases"].append(run_case(before, after, size=size, kind=kind, iterations=args.iterations,
                                           warmup=args.warmup, seed=result["seed"]))
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
