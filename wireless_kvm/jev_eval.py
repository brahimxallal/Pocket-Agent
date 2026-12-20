"""Operator-only Jev evaluation. Output contains metrics, never pixels or prompt text.

Run with ``python -m wireless_kvm.jev_eval --help``. Sending even synthetic images
requires both --key-file and --send-screens; this module never captures a screen.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import warnings
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

from PIL import Image, ImageDraw, ImageFont

from agent_kit.jev_types import MAX_TEXT, JevError, Thresholds

_OS = {"windows", "linux", "macos", "android", "other"}
_MAX_DIMENSION = 8192
_MAX_PIXELS = 16_777_216


def _text(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= MAX_TEXT


def _safe_relative_image(raw_image):
    if not _text(raw_image) or "\0" in raw_image:
        raise ValueError
    image_path = Path(raw_image)
    win_path = PureWindowsPath(raw_image)
    if (image_path.is_absolute() or raw_image.startswith(("/", "\\"))
            or win_path.is_absolute() or win_path.drive
            or ".." in image_path.parts or ".." in win_path.parts):
        raise ValueError
    if image_path.suffix.lower() not in {".png", ".jpg", ".jpeg"}:
        raise ValueError
    return image_path


def _resolve_image(base_root: Path, raw_image: str) -> Path:
    relative = _safe_relative_image(raw_image)
    resolved = (base_root / relative).resolve()
    if not resolved.is_relative_to(base_root) or not resolved.is_file():
        raise ValueError("invalid evaluation image path")
    return resolved


def _validate(labels):
    """Check the complete label schema before sending any image."""
    try:
        if not isinstance(labels, list):
            raise ValueError
        for item in labels:
            if item["os"] not in _OS or not _text(item["theme"]):
                raise ValueError
            _safe_relative_image(item["image"])
            if not all(isinstance(item[k], list) for k in ("targets", "see", "absent")):
                raise ValueError
            for target in item["targets"]:
                edges = target["box"]
                if not _text(target["describe"]) or not isinstance(edges, list) or len(edges) != 4:
                    raise ValueError
                if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in edges):
                    raise ValueError
                if not (edges[0] < edges[2] and edges[1] < edges[3]):
                    raise ValueError
            if any(not _text(check["statement"]) or type(check["truth"]) is not bool for check in item["see"]):
                raise ValueError
            if any(not _text(description) for description in item["absent"]):
                raise ValueError
    except (ValueError, KeyError, TypeError):
        raise ValueError("invalid evaluation labels") from None


def _iou(box, edges):
    if box is None:
        return None
    left, top, right, bottom = edges
    intersection = max(0, min(right, box.right) - max(left, box.left)) * max(0, min(bottom, box.bottom) - max(top, box.top))
    union = (right-left)*(bottom-top) + box.width*box.height - intersection
    return intersection / union


def _locate(asker, image, description, thresholds, locate, edges=None):
    try:
        result = locate(asker, image, description, thresholds)
    except JevError as exc:
        return {"accepted": False, "code": exc.code, "centre_hit": None, "iou": None,
                "presence": None, "box_confidence": None, "verification": None, "latency_ms": None}
    hit = None
    if edges is not None and result.accepted and result.point is not None:
        x, y = result.point
        hit = edges[0] <= x <= edges[2] and edges[1] <= y <= edges[3]
    return {"accepted": result.accepted, "code": result.code, "centre_hit": hit,
            "iou": _iou(result.box, edges) if edges is not None else None,
            "presence": result.presence, "verification": result.verification,
            "box_confidence": result.box.confidence if result.box else None,
            "latency_ms": result.latency_ms}


def _percentile(values, q):
    """Linear interpolation at (n-1)*q; empty populations have no measurement."""
    if not values:
        return None
    values = sorted(values)
    position = (len(values)-1)*q
    lower = int(position)
    upper = min(lower+1, len(values)-1)
    return values[lower] + (values[upper]-values[lower])*(position-lower)


def _summary(items):
    targets = [record for item in items for record in item["targets"].values()]
    absent = [record for item in items for record in item["absent"].values()]
    checks = [record for item in items for record in item["see"].values()]
    accepted = [record for record in targets if record["accepted"]]
    latencies = [record["latency_ms"] for record in targets+absent+checks if record["latency_ms"] is not None]
    return {"target_count": len(targets),
            "accepted_rate": len(accepted)/len(targets) if targets else None,
            # U2 acceptance includes point verification; retain accepted_rate for compatibility.
            "verified_accept_rate": len(accepted)/len(targets) if targets else None,
            "unverified_refusals": sum(record["code"] == "unverified_target" for record in targets),
            "centre_hit_rate": sum(record["centre_hit"] is True for record in accepted)/len(accepted) if accepted else None,
            "wrong_accept_count": sum(record["centre_hit"] is not True for record in accepted),
            "absent_false_positive_rate": sum(record["accepted"] for record in absent)/len(absent) if absent else None,
            "see_accuracy": sum(record["correct"] for record in checks)/len(checks) if checks else None,
            "p50_latency_ms": _percentile(latencies, 0.5), "p95_latency_ms": _percentile(latencies, 0.95)}


def evaluate(labels, asker, *, base_dir=".", thresholds=None, locate=None, see=None):
    """Evaluate labels using U2/U1, injectable so offline tests need no engine."""
    _validate(labels)
    if locate is None or see is None:
        from agent_kit import vision

        locate = locate if locate is not None else vision.locate
        see = see if see is not None else vision.see
    thresholds = thresholds if thresholds is not None else Thresholds()
    base_root = Path(base_dir).resolve()
    resolved_paths = [_resolve_image(base_root, item["image"]) for item in labels]
    items = {}
    for index, (item, resolved) in enumerate(zip(labels, resolved_paths)):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(resolved) as source:
                    width, height = source.size
                    if width > _MAX_DIMENSION or height > _MAX_DIMENSION or width * height > _MAX_PIXELS:
                        raise ValueError("evaluation image exceeds size limit")
                    image = source.convert("RGB")
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ValueError("evaluation image exceeds size limit") from None
        record = {"os": item["os"], "targets": {}, "absent": {}, "see": {}}
        try:
            for target_index, target in enumerate(item["targets"]):
                record["targets"][str(target_index)] = _locate(asker, image, target["describe"], thresholds, locate, target["box"])
            for absent_index, description in enumerate(item["absent"]):
                record["absent"][str(absent_index)] = _locate(asker, image, description, thresholds, locate)
            for see_index, check in enumerate(item["see"]):
                try:
                    result = see(asker, image, check["statement"], thresholds)
                except JevError as exc:
                    entry = {"value": None, "decision": "uncertain", "latency_ms": None, "code": exc.code}
                else:
                    entry = {"value": result.value, "decision": result.decision, "latency_ms": result.latency_ms}
                entry["correct"] = entry["decision"] == ("pass" if check["truth"] else "fail")
                record["see"][str(see_index)] = entry
        finally:
            image.close()
        items[str(index)] = record
    by_os = {os_name: _summary([item for item in items.values() if item["os"] == os_name])
             for os_name in sorted({item["os"] for item in items.values()})}
    return {"items": items, "summary": {"overall": _summary(list(items.values())), "by_os": by_os}}




def generate_synthetic(directory, *, seed=0):
    """Write 12 deterministic, entirely invented desktop scenes and labels.json."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    labels = []
    font = ImageFont.load_default(size=18)
    for os_name in ("windows", "linux", "macos"):
        for theme in ("light", "dark"):
            for width, height in ((1920, 1080), (1366, 768)):
                dark = theme == "dark"
                image = Image.new("RGB", (width, height), "#182434" if dark else "#cbd8e8")
                draw = ImageDraw.Draw(image)
                background, foreground = ("#282c34", "#eeeeee") if dark else ("#fafafa", "#202530")
                accent = (rng.randrange(30, 85), rng.randrange(95, 155), rng.randrange(170, 230))
                x, y, right, bottom = 70, 50, width-70, height-60
                draw.rectangle((x, y, right, bottom), fill=background, outline="#808080", width=2)
                draw.rectangle((x, y, right, y+44), fill="#383d48" if dark else "#e5e8ef")
                draw.text((x+145, y+12), "Synthetic Notes - Untitled", fill=foreground, font=font)
                if os_name == "macos":
                    for i, color in enumerate(("#ff6059", "#ffbe2f", "#29ca42")):
                        draw.ellipse((x+14+i*24, y+14, x+30+i*24, y+30), fill=color)
                elif os_name == "linux":
                    draw.text((right-65, y+12), "-  x", fill=foreground, font=font)
                    draw.rounded_rectangle((width//2-55, y+4, width//2+55, y+39), radius=8, outline="#808080")
                else:
                    draw.text((right-115, y+12), "_   []   X", fill=foreground, font=font)
                targets = []

                def label(description, rectangle):
                    left, top, right_edge, bottom_edge = rectangle
                    targets.append({"describe": description,
                        "box": [left/width, top/height, right_edge/width, bottom_edge/height]})

                draw.text((x+18, y+59), "File    Edit    View    Help", fill=foreground, font=font)
                label("the File menu", (x+14, y+52, x+59, y+83))
                field = (x+30, y+120, right-30, y+164)
                draw.rectangle(field, outline="#888888", width=2)
                draw.text((x+40, y+133), "Search notes", fill=foreground, font=font)
                label("the Search notes text field", field)
                draw.text((x+40, y+210), "A synthetic note for perception testing.", fill=foreground, font=font)
                icon_size = rng.choice((16, 20, 24))
                ix, iy = right-65, y+205
                draw.rectangle((ix, iy, ix+icon_size, iy+icon_size), outline=foreground, width=2)
                draw.line((ix+icon_size//2, iy+3, ix+icon_size//2, iy+icon_size-3), fill=foreground, width=2)
                draw.line((ix+3, iy+icon_size//2, ix+icon_size-3, iy+icon_size//2), fill=foreground, width=2)
                label("the small plus icon", (ix, iy, ix+icon_size, iy+icon_size))
                dx, dy = int(width*0.34), int(height*0.38)
                dw, dh = int(width*0.38), 220
                draw.rectangle((dx, dy, dx+dw, dy+dh), fill=background, outline="#808080", width=2)
                draw.text((dx+22, dy+24), "Save changes?", fill=foreground, font=font)
                draw.text((dx+22, dy+65), "Keep this synthetic note?", fill=foreground, font=font)
                for name, bx, fill in (("Cancel", dx+dw-248, background), ("Save", dx+dw-125, accent)):
                    button = (bx, dy+150, bx+105, dy+192)
                    draw.rounded_rectangle(button, radius=5, fill=fill, outline="#808080")
                    draw.text((bx+15, dy+161), name, fill=foreground, font=font)
                    label(f"the {name} button", button)
                filename = f"{os_name}-{theme}-{width}x{height}.png"
                image.save(directory / filename, format="PNG")
                image.close()
                labels.append({"image": filename, "os": os_name, "theme": theme, "targets": targets,
                    "absent": ["a red Delete button", "a password entry field"],
                    "see": [{"statement": "a dialog asking to save changes is visible", "truth": True},
                            {"statement": "a terminal window is visible", "truth": False}]})
    label_file = directory / "labels.json"
    label_file.write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8")
    return label_file


def main(argv=None, *, client_factory=None, locate=None, see=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file", help="operator-provided TypeSafe key file")
    parser.add_argument("--send-screens", action="store_true", help="explicitly allow sending the labeled images")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--labels", type=Path)
    source.add_argument("--synthetic", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if not args.key_file or not args.send_screens:
        parser.error("--key-file and --send-screens are required")
    try:
        labels_path = generate_synthetic(args.synthetic) if args.synthetic else args.labels
        labels = json.loads(labels_path.read_text(encoding="utf-8"))
        _validate(labels)
        if client_factory is None:
            from agent_kit.jev import JevClient

            client_factory = JevClient
        report = evaluate(labels, client_factory(args.key_file), base_dir=labels_path.parent,
                          locate=locate, see=see)
        destination = args.out or Path(".tmp/jev-eval") / (datetime.now(timezone.utc).strftime("%Y-%m-%d") + ".json")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    except JevError as exc:
        parser.error(exc.code)
    except (OSError, ValueError, ImportError):
        parser.error("evaluation input, output or vision implementation unavailable")
    print(json.dumps(report["summary"], indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
