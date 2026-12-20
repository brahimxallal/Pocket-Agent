"""Offline phone runtime report; optional OCR uses only a generated panel."""

import argparse
from contextlib import redirect_stdout
import importlib
from importlib import metadata
import io
import json
import os
from pathlib import Path
import platform
import sqlite3
import ssl
from time import perf_counter

REQUIRED_IMPORTS = ("numpy", "PIL", "onnxruntime", "cv2", "rapidocr", "yaml", "shapely", "pyclipper")
_DISTRIBUTIONS = {"PIL": "Pillow", "cv2": "opencv-python", "yaml": "PyYAML"}


def _memory(path):
    try:
        fields = {}
        for line in Path(path).read_text(encoding="ascii").splitlines():
            key, _, value = line.partition(":")
            if key in {"MemTotal", "MemAvailable"}:
                amount, unit = value.split()
                if unit != "kB" or int(amount) < 0:
                    return None
                fields[key] = int(amount)
        return {"total": fields["MemTotal"], "available": fields["MemAvailable"]}
    except (OSError, ValueError, KeyError, UnicodeError):
        return None


def _ocr(reader_factory, clock):
    from PIL import Image, ImageDraw, ImageFont

    roi = (64, 64, 600, 160)
    with Image.new("RGB", (800, 320), "white") as image:
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=18)
        for row in range(6):
            draw.text((roi[0] + 12, roi[1] + 6 + row * 24),
                      f"Status line {row + 1} READY", font=font, fill="black")
        # Include factory construction and the first lazy model load in cold time.
        start = clock()
        if reader_factory is None:
            from agent_kit.textreader import TextReader
            reader_factory = TextReader
        reader = reader_factory()
        lines = reader.read(image, binding="cold")
        first_ms = round((clock() - start) * 1000, 3)
        warm, unchanged = [], []
        for sample in range(5):
            # A new binding forces inference; the identical second read tests caching.
            start = clock()
            reader.read(image, roi=roi, binding=sample)
            warm.append(round((clock() - start) * 1000, 3))
            start = clock()
            reader.read(image, roi=roi, binding=sample)
            unchanged.append(round((clock() - start) * 1000, 3))
    return {"lines": len(lines), "first_ms": first_ms, "warm_roi_ms": warm,
            "unchanged_ms": unchanged}


def collect(*, ocr=False, importer=importlib.import_module, reader_factory=None,
            meminfo=Path("/proc/meminfo"), environ=None, clock=perf_counter):
    """Inspect imports without connecting or downloading; errors disclose types only."""
    environ = os.environ if environ is None else environ
    report = {
        "python": {"version": platform.python_version(), "implementation": platform.python_implementation()},
        "platform": {"system": platform.system(), "machine": platform.machine(), "release": platform.release()},
        "termux": "com.termux" in Path(environ.get("PREFIX", "")).parts,
        "cpu_count": os.cpu_count(), "memory_kb": _memory(meminfo), "imports": {},
        "onnxruntime_providers": [], "openssl": ssl.OPENSSL_VERSION, "sqlite": sqlite3.sqlite_version,
    }
    # Some third-party imports print banners. Keep stdout a single JSON object.
    with redirect_stdout(io.StringIO()):
        for name in REQUIRED_IMPORTS:
            try:
                module = importer(name)
                version = getattr(module, "__version__", None)
                if version is None:
                    try:
                        version = metadata.version(_DISTRIBUTIONS.get(name, name))
                    except metadata.PackageNotFoundError:
                        pass
                if name == "onnxruntime":
                    report["onnxruntime_providers"] = list(module.get_available_providers())
                report["imports"][name] = {"ok": True, "version": str(version) if version else None,
                                           "error": None}
            except Exception as error:
                report["imports"][name] = {"ok": False, "version": None, "error": type(error).__name__}
        if ocr and all(item["ok"] for item in report["imports"].values()):
            try:
                report["ocr"] = _ocr(reader_factory, clock)
            except Exception as error:
                report["ocr"] = {"lines": 0, "error": type(error).__name__}
    return report


def main(argv=None, **injected):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ocr", action="store_true")
    args = parser.parse_args(argv)
    report = collect(ocr=args.ocr, **injected)
    print(json.dumps(report, sort_keys=True))
    ok = all(item["ok"] for item in report["imports"].values())
    return 0 if ok and (not args.ocr or report.get("ocr", {}).get("lines", 0) > 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
