"""Shared validation and capture for the image-capable agent adapters."""
import math
from typing import Any, Dict, Mapping, Optional

from .kvm_client import LocalKVMClient, LocalKVMError, Screenshot


def observation_options(options: Mapping[str, Any], reference: Optional[Screenshot] = None) -> Dict[str, Any]:
    """Validate before input, preserving the reference crop unless explicitly replaced."""
    if not isinstance(options, dict):
        raise ValueError("observe must be an object")
    if set(options) - {"max_width", "quality", "format", "grid", "roi"}:
        raise ValueError("unknown observation option")
    values = dict(options)
    width = values.get("max_width", 1280)
    if isinstance(width, bool) or not isinstance(width, int) or not 64 <= width <= 3840:
        raise ValueError("max_width must be an integer from 64 to 3840")
    quality = values.get("quality", 0.85)
    if (isinstance(quality, bool) or not isinstance(quality, (int, float)) or
            not math.isfinite(quality) or not 0.1 <= quality <= 1):
        raise ValueError("quality must be a finite number from 0.1 to 1")
    if values.get("format", "jpeg") not in ("jpeg", "png"):
        raise ValueError("format must be jpeg or png")
    if not isinstance(values.get("grid", False), bool):
        raise ValueError("grid must be a boolean")
    if "roi" in values:
        roi = values["roi"]
        if (not isinstance(roi, (list, tuple)) or len(roi) != 4 or
                any(isinstance(v, bool) or not isinstance(v, int) for v in roi) or
                roi[0] < 0 or roi[1] < 0 or roi[2] < 1 or roi[3] < 1):
            raise ValueError("roi must contain nonnegative x/y and positive width/height integers")
        if reference is not None and (roi[0] + roi[2] > reference.screen_w or
                                      roi[1] + roi[3] > reference.screen_h):
            raise ValueError("roi exceeds the reference screen dimensions")
    elif reference is not None and reference.roi != (0, 0, reference.screen_w, reference.screen_h):
        values["roi"] = list(reference.roi)
    values.setdefault("max_width", 1280)
    return values


def capture_observation(client: LocalKVMClient, options: Mapping[str, Any],
                        reference: Optional[Screenshot] = None, cancelled: Any = None) -> Screenshot:
    """Capture after input while rejecting cancellation or a changed control/source state."""
    def check_cancelled() -> None:
        if cancelled is not None and cancelled.is_set():
            raise LocalKVMError("cancelled", "session cancelled; observation discarded")

    check_cancelled()
    epoch = client.status().get("agent", {}).get("control_epoch")
    if not isinstance(epoch, str) or not epoch:
        raise LocalKVMError("bad_response", "server did not report a control epoch")
    if reference is not None and epoch != reference.control_epoch:
        raise LocalKVMError("stale_control", "control epoch changed after input; observe again")
    check_cancelled()
    shot = client.screenshot(fresh=True, **options)
    check_cancelled()
    if not shot.observation_id or shot.control_epoch != epoch:
        raise LocalKVMError("stale_observation", "control epoch changed during observation; discard and observe again")
    if "roi" in options and tuple(options["roi"]) != shot.roi:
        raise LocalKVMError("stale_observation", "returned crop differs from the requested crop; image discarded")
    if shot.freshness == "stale":
        raise LocalKVMError("stale_observation", "captured frame is stale; observe again")
    if reference is not None and (shot.source_generation != reference.source_generation or
                                  shot.observation_id == reference.observation_id or
                                  (shot.screen_w, shot.screen_h) != (reference.screen_w, reference.screen_h)):
        raise LocalKVMError("stale_observation", "source changed or observation was reused; observe again")
    if shot.image_w <= 0 or shot.image_h <= 0:
        raise LocalKVMError("bad_response", "server did not report the image size")
    return shot


def observation_error(error: Exception) -> Dict[str, str]:
    """Keep an observation failure separate from the input delivery result."""
    return {"code": error.code if isinstance(error, LocalKVMError) else "observation_failed",
            "error": error.message if isinstance(error, LocalKVMError) else "observation failed",
            "recovery": "Input result is preserved. Request an observation only; never replay the action. "
                        "If paused or cancelled, stop and follow the session recovery instructions."}
