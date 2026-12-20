"""Local Set-of-Mark OCR overlays bound to one exact screenshot observation.

OCR text is untrusted screen content, and text regions are not proof of clickable
controls. This module performs no input actions and keeps no latest-frame cache.
"""

import hashlib
import importlib
import math
import threading
import warnings
from dataclasses import dataclass, field, replace
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Mapping, Optional, Tuple

from .kvm_client import Screenshot

MAX_IMAGE_BYTES = 24 * 1024 * 1024
MAX_IMAGE_DIMENSION = 8192
MAX_IMAGE_PIXELS = 16_777_216
MAX_DETECTIONS = 1000
MAX_MARKS = 200
MAX_TEXT_CHARS = 512


class PerceptionError(Exception):
    """An explicit, screen-content-free perception/setup failure."""

    def __init__(self, message: str, code: str = "perception_failed"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Detection:
    """Detector output in half-open screenshot pixel coordinates (x0, y0, x1, y1)."""

    text: str
    bbox: Tuple[float, float, float, float]
    confidence: float


@dataclass(frozen=True)
class Mark:
    id: int
    text: str
    bbox: Optional[Tuple[float, float, float, float]] = None
    confidence: Optional[float] = None
    kind: str = "ocr_text"
    point: Optional[Tuple[int, int]] = None
    model: Optional[str] = None
    model_family: Optional[str] = None
    endpoint: Optional[str] = None

    def __post_init__(self):
        if self.kind == "ocr_text":
            if (self.bbox is None or self.confidence is None or self.point is not None
                    or any(value is not None for value in (self.model, self.model_family, self.endpoint))):
                raise PerceptionError("OCR marks require only box and confidence geometry")
        elif self.kind == "visual_point":
            if (self.bbox is not None or self.confidence is not None
                    or not isinstance(self.point, tuple) or len(self.point) != 2
                    or any(type(value) is not int or value < 0 for value in self.point)
                    or not isinstance(self.text, str) or not 1 <= len(self.text) <= 200 or not self.text.strip()
                    or any(not isinstance(value, str) or not value.strip()
                           for value in (self.model, self.model_family, self.endpoint))):
                raise PerceptionError("invalid visual point or provenance")
        else:
            raise PerceptionError("unknown mark kind")

    def metadata(self) -> Dict[str, Any]:
        if self.kind == "visual_point":
            return {"id": self.id, "kind": self.kind, "point": list(self.point),
                    "point_format": "xy_screenshot_pixel_indices", "label": self.text,
                    "label_trust": "untrusted", "interactive": "unknown", "trust": "untrusted_content",
                    "labels": ["interactivity unknown", "content untrusted", "model guess"],
                    "provenance": {"model": self.model, "model_family": self.model_family,
                                   "endpoint": self.endpoint}}
        return {"id": self.id, "text": self.text, "bbox": list(self.bbox),
                "confidence": self.confidence, "kind": self.kind,
                "interactive": "unknown", "trust": "untrusted_screen_content"}


@dataclass(frozen=True)
class PerceptionResult:
    data: bytes = field(repr=False)
    observation_id: str
    control_epoch: Optional[str]
    source_generation: Optional[str]
    image_width: int
    image_height: int
    screen_width: int
    screen_height: int
    roi: Tuple[int, int, int, int]
    marks: Tuple[Mark, ...]
    detector: str
    source_sha256: str
    source_metadata_present: bool = False
    truncated: bool = False
    discarded_count: int = 0
    mime: str = "image/png"

    def metadata(self) -> Dict[str, Any]:
        return {"observation_id": self.observation_id,
                "control_epoch": self.control_epoch,
                "source_generation": self.source_generation,
                "image_width": self.image_width, "image_height": self.image_height,
                "screen_width": self.screen_width, "screen_height": self.screen_height,
                "roi": list(self.roi),
                "scale_to_screen": [self.roi[2] / self.image_width,
                                    self.roi[3] / self.image_height],
                "marks": [mark.metadata() for mark in self.marks],
                "detector": self.detector, "trust": "untrusted_screen_content",
                "source_sha256": self.source_sha256,
                "source_metadata_present": self.source_metadata_present,
                "truncated": self.truncated, "discarded_count": self.discarded_count,
                "bbox_format": "xyxy_half_open_screenshot_pixels",
                "interactive_elements_verified": False}


class PerceptionEngine:
    """Detect text, label candidates, and return a PNG without changing coordinates."""

    def __init__(self, detector: Optional[Callable[[Any], Iterable[Detection]]] = None,
                 max_marks: int = 100, min_confidence: float = 0.5):
        if type(max_marks) is not int or not 1 <= max_marks <= MAX_MARKS:
            raise ValueError("max_marks must be between 1 and 200")
        if (isinstance(min_confidence, bool) or not isinstance(min_confidence, (int, float))
                or not math.isfinite(min_confidence) or not 0 <= min_confidence <= 1):
            raise ValueError("min_confidence must be finite and between 0 and 1")
        self.detector = detector
        self.max_marks = max_marks
        self.min_confidence = min_confidence
        self._ocr_cache = None
        self._ocr_cache_lock = threading.Lock()

    def analyze(self, shot: Screenshot) -> PerceptionResult:
        try:
            from PIL import ImageDraw
        except ImportError:
            raise PerceptionError("Pillow is required for local perception.",
                                  "perception_unavailable") from None

        image, metadata_present = _decode_source(shot)
        try:
            source_sha256 = hashlib.sha256(shot.data).hexdigest()
            max_marks, min_confidence = self.max_marks, self.min_confidence
            try:
                with self._ocr_cache_lock:
                    if self.detector is None:
                        self.detector = RapidOCRDetector()
                    detector = self.detector
                    # Reuse computation only after decoding/validating this fresh source.
                    # Keep one bounded text/box tuple, never an image or observation handle.
                    cache_key = ((detector, source_sha256, shot.mime, shot.image_w, shot.image_h,
                                  shot.screen_w, shot.screen_h, shot.roi, shot.control_epoch,
                                  shot.source_generation, max_marks, min_confidence)
                                 if type(detector) is RapidOCRDetector else None)
                    cached = (self._ocr_cache[1] if cache_key is not None and self._ocr_cache is not None
                              and self._ocr_cache[0] == cache_key else None)
                if cached is not None:
                    detections, discarded, truncated = cached
                else:
                    detections, discarded, truncated, seen = [], 0, False, set()
                    for count, detection in enumerate(detector(image), 1):
                        if count > MAX_DETECTIONS:
                            raise PerceptionError("detector candidate limit exceeded")
                        detection = _validate_detection(detection, shot.image_w, shot.image_h)
                        if not detection.text.strip() or detection.confidence < min_confidence:
                            discarded += 1
                            continue
                        if len(detection.text) > MAX_TEXT_CHARS:
                            truncated = True
                            detection = Detection(detection.text[:MAX_TEXT_CHARS], detection.bbox,
                                                  detection.confidence)
                        if detection in seen:
                            discarded += 1
                            continue
                        seen.add(detection)
                        detections.append(detection)
                    detections.sort(key=lambda d: (d.bbox[1], d.bbox[0], d.bbox[3], d.bbox[2],
                                                   d.text, -d.confidence))
                    truncated = truncated or len(detections) > max_marks
                    detections = tuple(detections[:max_marks])
                    if cache_key is not None:
                        with self._ocr_cache_lock:
                            self._ocr_cache = (cache_key, (detections, discarded, truncated))
            except PerceptionError:
                raise
            except Exception:
                raise PerceptionError("local detector failed; check local backend setup") from None
            marks = tuple(Mark(index, d.text, d.bbox, d.confidence)
                          for index, d in enumerate(detections, 1))
            draw = ImageDraw.Draw(image)
            for mark in marks:
                x0, y0, x1, y1 = mark.bbox
                draw.rectangle((math.floor(x0), math.floor(y0), math.ceil(x1) - 1,
                                math.ceil(y1) - 1), outline="#ed1b35", width=2)
                label = str(mark.id)
                label_width = 8 * len(label) + 4
                label_x = max(0, min(x0, shot.image_w - label_width - 1))
                label_y = max(0, min(y0, shot.image_h - 14))
                draw.rectangle((label_x, label_y, label_x + label_width, label_y + 13),
                               fill="#ed1b35")
                draw.text((label_x + 2, label_y), label, fill="white")
            output = BytesIO()
            image.save(output, format="PNG")
            return PerceptionResult(output.getvalue(), shot.observation_id, shot.control_epoch,
                                    shot.source_generation, shot.image_w, shot.image_h,
                                    shot.screen_w, shot.screen_h, shot.roi, marks,
                                    getattr(detector, "name", "injected_local_detector"),
                                    source_sha256, metadata_present,
                                    truncated, discarded)
        finally:
            image.close()


def image_only(shot: Screenshot) -> PerceptionResult:
    """Validate and return unmarked pixels without loading or running OCR."""
    image, metadata_present = _decode_source(shot)
    try:
        output = BytesIO()
        image.save(output, format="PNG")
        return PerceptionResult(output.getvalue(), shot.observation_id, shot.control_epoch,
            shot.source_generation, shot.image_w, shot.image_h, shot.screen_w, shot.screen_h,
            shot.roi, (), "none", hashlib.sha256(shot.data).hexdigest(), metadata_present)
    finally:
        image.close()


def prepare_grounding_png(shot: Screenshot, *, size=None) -> bytes:
    """Bounded, metadata-free source pixels, optionally resized without crop/pad."""
    from PIL import Image

    if size is not None and (len(size) != 2
            or any(type(v) is not int or not 1 <= v <= MAX_IMAGE_DIMENSION for v in size)
            or size[0] * size[1] > MAX_IMAGE_PIXELS):
        raise PerceptionError("prepared image exceeds perception dimension limits")
    image, _ = _decode_source(shot)
    try:
        if size is not None and size != image.size:
            resized = image.resize(size, Image.Resampling.BICUBIC)
            image.close()
            image = resized
        return _encode_png(image)
    except OSError:
        raise PerceptionError("cannot prepare bounded grounding image") from None
    finally:
        image.close()


def _encode_png(image) -> bytes:
    output = BytesIO()
    image.save(output, format="PNG")
    data = output.getvalue()
    if len(data) > MAX_IMAGE_BYTES:
        raise PerceptionError("prepared image exceeds perception byte limits")
    return data


def append_visual_point(result: PerceptionResult, *, point, query, model, model_family,
                        endpoint) -> PerceptionResult:
    """Append one immutable model guess; preserve all OCR marks and source identity."""
    from PIL import Image, ImageDraw

    if len(result.marks) >= MAX_MARKS:
        raise PerceptionError("all mark IDs are occupied", "grounding_capacity_exceeded")
    if any(mark.kind != "ocr_text" for mark in result.marks):
        raise PerceptionError("only one visual point is allowed per observation")
    mark = Mark(len(result.marks) + 1, query, kind="visual_point", point=point,
                model=model, model_family=model_family, endpoint=endpoint)
    x, y = mark.point
    if x >= result.image_width or y >= result.image_height:
        raise PerceptionError("visual point is outside the screenshot")
    # The existing overlay is locally generated, bounded and metadata-free.
    with Image.open(BytesIO(result.data)) as image:
        draw = ImageDraw.Draw(image)
        color = "#0066cc"
        label = str(mark.id)
        width = 8 * len(label) + 4
        bx = max(0, min(x + 7, result.image_width - width - 1))
        by = max(0, min(y + 7, result.image_height - 14))
        draw.rectangle((bx, by, bx + width, by + 13), fill=color)
        draw.text((bx + 2, by), label, fill="white")
        draw.line((x - 5, y, x + 5, y), fill=color, width=1)
        draw.line((x, y - 5, x, y + 5), fill=color, width=1)
        draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=color)
        data = _encode_png(image)
    return replace(result, data=data, marks=result.marks + (mark,))


def _decode_source(shot: Screenshot):
    from PIL import Image

    _validate_binding(shot)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(shot.data), formats=("PNG", "JPEG")) as source:
                if source.size != (shot.image_w, shot.image_h):
                    raise PerceptionError("image dimensions do not match observation metadata")
                if shot.mime != {"PNG": "image/png", "JPEG": "image/jpeg"}[source.format]:
                    raise PerceptionError("image format does not match observation metadata")
                if getattr(source, "n_frames", 1) != 1:
                    raise PerceptionError("animated images are not screenshot observations")
                metadata_present = bool(source.info)
                if sum(len(str(k)) + len(str(v)) for k, v in source.info.items()) > 65536:
                    raise PerceptionError("image metadata exceeds perception limits")
                image = source.convert("RGB")
                image.info.clear()
    except PerceptionError:
        raise
    except Exception:
        raise PerceptionError("cannot decode bounded screenshot image") from None
    return image, metadata_present


def _validate_binding(shot: Screenshot) -> None:
    for value in (shot.observation_id, shot.control_epoch, shot.source_generation):
        if value is not None and (not isinstance(value, str) or not 1 <= len(value) <= 256):
            raise PerceptionError("invalid observation binding")
    if not shot.observation_id:
        raise PerceptionError("an exact observation_id is required")
    for value in (shot.image_w, shot.image_h, shot.screen_w, shot.screen_h):
        if type(value) is not int or not 1 <= value <= 65536:
            raise PerceptionError("invalid observation dimensions")
    if (max(shot.image_w, shot.image_h) > MAX_IMAGE_DIMENSION
            or shot.image_w * shot.image_h > MAX_IMAGE_PIXELS):
        raise PerceptionError("image exceeds perception dimension limits")
    if not isinstance(shot.data, bytes) or not 1 <= len(shot.data) <= MAX_IMAGE_BYTES:
        raise PerceptionError("image exceeds perception byte limits")
    crop_w = shot.screen_w if shot.crop_w is None else shot.crop_w
    crop_h = shot.screen_h if shot.crop_h is None else shot.crop_h
    if (any(type(v) is not int for v in (shot.crop_x, shot.crop_y, crop_w, crop_h))
            or min(shot.crop_x, shot.crop_y) < 0 or min(crop_w, crop_h) < 1
            or shot.crop_x + crop_w > shot.screen_w or shot.crop_y + crop_h > shot.screen_h):
        raise PerceptionError("invalid observation crop")


def _validate_rgb_image(image: Any) -> None:
    from PIL import Image

    if (not isinstance(image, Image.Image) or image.mode != "RGB"
            or max(image.size) > MAX_IMAGE_DIMENSION
            or image.width * image.height > MAX_IMAGE_PIXELS
            or min(image.size) < 1):
        raise PerceptionError("a bounded decoded RGB image is required")


def _validate_detection(detection: Detection, width: int, height: int) -> Detection:
    if not isinstance(detection, Detection) or not isinstance(detection.text, str):
        raise PerceptionError("invalid detector output")
    try:
        values = tuple(detection.bbox) + (detection.confidence,)
        if len(values) != 5 or any(isinstance(v, (bool, str, bytes)) for v in values):
            raise ValueError()
        x0, y0, x1, y1, confidence = map(float, values)
        if (not all(math.isfinite(v) for v in (x0, y0, x1, y1, confidence))
                or not 0 <= x0 < x1 <= width or not 0 <= y0 < y1 <= height
                or not 0 <= confidence <= 1):
            raise ValueError()
    except (TypeError, ValueError, OverflowError):
        raise PerceptionError("invalid detector geometry or confidence") from None
    return Detection(detection.text, (x0, y0, x1, y1), confidence)


class RapidOCRDetector:
    """Optional RapidOCR ONNX CPU backend using existing local models only.

    The isolated perception environment uses rapidocr 3.10.0. The bundled det,
    cls and rec models are discovered without initializing RapidOCR; all three
    explicit model paths are passed to bypass its automatic download path.
    Custom ``model_paths`` is an operator-supplied mapping of det/cls/rec paths.
    No URLs, raw input paths, visualization downloads or screen logging are used.
    This is application-level configuration, not an OS network sandbox.
    """

    name = "rapidocr_onnx_cpu"

    def __init__(self, model_paths: Optional[Mapping[str, str]] = None):
        try:
            rapidocr = importlib.import_module("rapidocr")
        except ImportError:
            raise PerceptionError("RapidOCR and ONNX Runtime are required in the local "
                                  "perception environment.", "perception_unavailable") from None
        try:
            if model_paths is None:
                model_dir = Path(rapidocr.__file__).resolve().parent / "models"
                paths = {}
                for role in ("det", "cls", "rec"):
                    matches = list(model_dir.glob("*_" + role + "_*.onnx"))
                    if len(matches) != 1:
                        raise ValueError()
                    paths[role] = matches[0]
            else:
                if set(model_paths) != {"det", "cls", "rec"}:
                    raise ValueError()
                paths = {role: Path(value) for role, value in model_paths.items()}
            if any(not path.is_file() or path.stat().st_size <= 0 for path in paths.values()):
                raise ValueError()
        except (AttributeError, OSError, TypeError, ValueError):
            raise PerceptionError("Existing local det/cls/rec models are required; "
                                  "automatic model downloads are disabled.",
                                  "perception_unavailable") from None
        params = {role.capitalize() + ".model_path": str(path.resolve())
                  for role, path in paths.items()}
        params.update({"Global.log_level": "error", "Global.text_score": 0.0,
                       "Global.use_det": True, "Global.use_cls": True, "Global.use_rec": True,
                       "EngineConfig.onnxruntime.use_cuda": False,
                       "EngineConfig.onnxruntime.use_dml": False,
                       "EngineConfig.onnxruntime.use_cann": False,
                       "EngineConfig.onnxruntime.use_coreml": False})
        try:
            self._engine = rapidocr.RapidOCR(params=params)
        except Exception:
            raise PerceptionError("RapidOCR initialization failed; verify the local CPU "
                                  "runtime and model installation.",
                                  "perception_unavailable") from None
        self._lock = threading.Lock()

    def __call__(self, image: Any) -> Iterable[Detection]:
        try:
            width, height = image.size
            with self._lock:
                output = self._engine(image)
            boxes, texts, scores = output.boxes, output.txts, output.scores
            if all(seq is None or len(seq) == 0 for seq in (boxes, texts, scores)):
                return []
            if boxes is None or texts is None or scores is None:
                raise ValueError()
            if not len(boxes) == len(texts) == len(scores) or len(boxes) > MAX_DETECTIONS:
                raise ValueError()
            detections = []
            for polygon, text, score in zip(boxes, texts, scores):
                if len(polygon) != 4 or any(len(point) != 2 for point in polygon):
                    raise ValueError()
                coords = [float(v) for point in polygon for v in point]
                if not all(math.isfinite(v) for v in coords):
                    raise ValueError()
                xs, ys = coords[::2], coords[1::2]
                x0 = max(0.0, min(float(width), min(xs)))
                y0 = max(0.0, min(float(height), min(ys)))
                x1 = max(0.0, min(float(width), max(xs)))
                y1 = max(0.0, min(float(height), max(ys)))
                if x0 < x1 and y0 < y1:
                    detections.append(Detection(text, (x0, y0, x1, y1), score))
            return detections
        except Exception:
            raise PerceptionError("local RapidOCR detector failed or returned invalid output") from None

    def read_line(self, image: Any) -> tuple[Detection, ...]:
        """Recognize a selected upright line; its box describes the input crop."""
        _validate_rgb_image(image)
        try:
            with self._lock:
                engine = self._engine
                modes = engine.use_det, engine.use_cls, engine.use_rec
                try:
                    output = engine(image, use_det=False, use_cls=False, use_rec=True)
                finally:
                    # RapidOCR call options persist on the shared engine.
                    engine.use_det, engine.use_cls, engine.use_rec = modes
            texts, scores = output.txts, output.scores
            if all(seq is None or len(seq) == 0 for seq in (texts, scores)):
                return ()
            if any(seq is None or isinstance(seq, (str, bytes)) or len(seq) != 1
                   for seq in (texts, scores)):
                raise ValueError()
            line = _validate_detection(Detection(texts[0], (0, 0, *image.size), scores[0]),
                                       *image.size)
            if not line.text.strip():
                return ()
            return (replace(line, text=line.text[:MAX_TEXT_CHARS]),)
        except Exception:
            raise PerceptionError("local RapidOCR line recognition failed or returned invalid output") from None
