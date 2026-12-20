"""Pure acceptance policy for untrusted Jev perception; never authorizes input."""
from dataclasses import dataclass
import math
from typing import Any, Literal

from PIL import ImageDraw

from .jev_types import Asker, Box, Thresholds, box, choice, noul
from .textreader import find_text


@dataclass(frozen=True)
class LocateResult:
    accepted: bool
    code: Literal["target_not_found", "ambiguous_target", "low_confidence",
                  "box_too_large", "refine_rejected", "unverified_target"] | None
    point: tuple[float, float] | None
    box: Box | None
    presence: float
    latency_ms: float
    requests: int
    verification: float | None = None


@dataclass(frozen=True)
class SeeResult:
    value: float
    decision: Literal["pass", "fail", "uncertain"]
    latency_ms: float


@dataclass(frozen=True)
class VerifyResult:
    value: float
    passed: bool
    latency_ms: float


def verify_point(asker: Asker, image: Any, point: tuple[float, float],
                 describe: str, thresholds: Thresholds) -> VerifyResult:
    """Check a marked full-frame fractional point; never mutate the source frame."""
    width, height = image.size
    w, h = min(360, width), min(280, height)
    cx = max(0, min(width - 1, round(point[0] * width)))
    cy = max(0, min(height - 1, round(point[1] * height)))
    x = max(0, min(width - w, cx - w // 2))
    y = max(0, min(height - h, cy - h // 2))
    marked = image.crop((x, y, x + w, y + h))
    try:
        cx, cy = cx - x, cy - y
        draw = ImageDraw.Draw(marked)
        draw.ellipse((cx - 9, cy - 9, cx + 9, cy + 9), outline="red", width=3)
        draw.line((cx - 16, cy, cx + 16, cy), fill="red", width=2)
        draw.line((cx, cy - 16, cx, cy + 16), fill="red", width=2)
        answers = asker.ask(marked, {
            "on": noul(f"The red crosshair is inside the clickable area of {describe}")})
        value = answers.nouls["on"]
        return VerifyResult(value, value >= thresholds.verify, answers.latency_ms)
    finally:
        marked.close()


def _refinement_crop(image, coarse, *, region=None):
    width, height = image.size
    w = min(width, 1568, max(280, math.ceil(3 * coarse.width * width)))
    h = min(height, 1568, max(280, math.ceil(3 * coarse.height * height)))
    cx, cy = coarse.center
    x = max(0, min(width - w, math.floor(cx * width - w / 2)))
    y = max(0, min(height - h, math.floor(cy * height - h / 2)))
    if region is not None:
        rx, ry, rw, rh = region
        right, bottom = min(x + w, rx + rw), min(y + h, ry + rh)
        x, y = max(x, rx), max(y, ry)
        w, h = right - x, bottom - y
        if w <= 0 or h <= 0:
            return None
    return x, y, w, h


def text_crop(image, coarse, *, region=None):
    """Expand a full-frame box threefold for OCR, bounded by frame and IN region."""
    width, height = image.size
    w = min(width, max(400, math.ceil(3 * (coarse.right * width - coarse.left * width))))
    h = min(height, max(240, math.ceil(3 * (coarse.bottom * height - coarse.top * height))))
    cx, cy = coarse.center
    x = max(0, min(width - w, math.floor(cx * width - w / 2)))
    y = max(0, min(height - h, math.floor(cy * height - h / 2)))
    if region is not None:
        rx, ry, rw, rh = region
        right, bottom = min(x + w, rx + rw), min(y + h, ry + rh)
        x, y = max(x, rx), max(y, ry)
        w, h = right - x, bottom - y
        if w <= 0 or h <= 0:
            return None
    return x, y, w, h


def locate(asker: Asker, image: Any, describe: str, thresholds: Thresholds, *,
           region: tuple[int, int, int, int] | None = None,
           floor_raise: float = 0.0, reader=None) -> LocateResult:
    answers = asker.ask(image, {
        "present": noul(f"{describe} is visible on the screen"),
        "count": choice(f"How many matches for {describe} are visible?", (
            ("none", "No matching target is visible"),
            ("several", "More than one matching target is visible"),
            ("one", "Exactly one matching target is visible"))),
        "where": box(describe),
    }, crop=region)
    presence = answers.nouls["present"]
    count, coarse = answers.choices["count"], answers.boxes["where"]
    latency, requests = answers.latency_ms, 1
    floor = thresholds.tap + floor_raise
    code = None
    if presence < thresholds.presence or count.choice == "none":
        code = "target_not_found"
    elif count.choice != "one" or count.probabilities.get("several", 0) >= thresholds.several:
        code = "ambiguous_target"
    # Click confidence floor follows onehumanbeing/esp32-iphone-agent (MIT).
    elif coarse.confidence < floor:
        code = "low_confidence"
    elif coarse.width * coarse.height > thresholds.max_box_area:
        code = "box_too_large"
    if code:
        return LocateResult(False, code, None, coarse, presence, latency, requests)
    accepted = coarse
    if coarse.width < thresholds.small_box or coarse.height < thresholds.small_box:
        window = _refinement_crop(image, coarse, region=region)
        if window is None:
            return LocateResult(False, "refine_rejected", None, coarse, presence, latency, requests)
        refined = asker.ask(image, {"where": box(describe)}, crop=window)
        latency += refined.latency_ms
        requests += 1
        accepted = refined.boxes["where"]
        cx, cy = accepted.center
        if (accepted.confidence < floor
                or not coarse.left - coarse.width <= cx <= coarse.right + coarse.width
                or not coarse.top - coarse.height <= cy <= coarse.bottom + coarse.height):
            return LocateResult(False, "refine_rejected", None, accepted, presence, latency, requests)
        if accepted.width * accepted.height > thresholds.max_box_area:
            return LocateResult(False, "box_too_large", None, accepted, presence, latency, requests)
    verification = verify_point(asker, image, accepted.center, describe, thresholds)
    latency += verification.latency_ms
    requests += 1
    point = accepted.center
    if not verification.passed and reader is not None and describe.count("'") == 2:
        label = describe.split("'")[1]
        roi = text_crop(image, coarse, region=region)
        if label.strip() and roi is not None:
            lines = reader.read(image, roi=roi)
            # A quoted label is literal text, including pipes and backslashes.
            pattern = label.replace("\\", "\\\\").replace("|", "\\|")
            match = find_text(lines, pattern, region=roi)
            if match is not None and match.matches == 1:
                point = (min(1, (match.point[0] + .5) / image.width),
                         min(1, (match.point[1] + .5) / image.height))
                verification = verify_point(asker, image, point, describe, thresholds)
                latency += verification.latency_ms
                requests += 1
    if not verification.passed:
        return LocateResult(False, "unverified_target", None, accepted, presence,
                            latency, requests, verification.value)
    return LocateResult(True, None, point, accepted, presence, latency,
                        requests, verification.value)


def see(asker: Asker, image: Any, statement: str, thresholds: Thresholds, *,
        region: tuple[int, int, int, int] | None = None) -> SeeResult:
    answers = asker.ask(image, {"see": noul(statement)}, crop=region)
    value = answers.nouls["see"]
    decision = ("pass" if value >= thresholds.see_pass
                else "fail" if value <= thresholds.see_fail else "uncertain")
    return SeeResult(value, decision, answers.latency_ms)
