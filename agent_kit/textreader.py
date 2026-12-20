"""Local, text-only OCR for script checkpoints, with one bounded in-memory cache.

Screen text is untrusted content, never input authority. Nothing here captures,
persists, logs, or sends images. The factory contract is ``factory() -> callable``;
that callable receives an RGB PIL crop and returns crop-local ``Detection`` boxes.
"""

import math
import os
import hashlib
import threading
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher

from .perception import (
    MAX_DETECTIONS,
    MAX_TEXT_CHARS,
    Detection,
    PerceptionError,
    RapidOCRDetector,
    _validate_detection,
    _validate_rgb_image,
)

_TILE = 64
_PAD = 16


def _intersects(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _union(a, b):
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _padded(box, bounds):
    return (max(bounds[0], math.floor(box[0]) - _PAD),
            max(bounds[1], math.floor(box[1]) - _PAD),
            min(bounds[2], math.ceil(box[2]) + _PAD),
            min(bounds[3], math.ceil(box[3]) + _PAD))


def _tile_map(image, bounds):
    # Exact RGB digests also detect equal-luminance color changes. Only this
    # small map survives the call, rather than retaining a raw previous frame.
    tiles = []
    for y in range(bounds[1], bounds[3], _TILE):
        for x in range(bounds[0], bounds[2], _TILE):
            with image.crop((x, y, min(x + _TILE, bounds[2]), min(y + _TILE, bounds[3]))) as tile:
                tiles.append(hashlib.blake2b(tile.tobytes(), digest_size=16).digest())
    return tuple(tiles)


def _changed_regions(old, new, bounds):
    columns = (bounds[2] - bounds[0] + _TILE - 1) // _TILE
    changed = {(index % columns, index // columns)
               for index, (a, b) in enumerate(zip(old, new)) if a != b}
    regions = []
    while changed:
        start = changed.pop()
        component, pending = [start], [start]
        while pending:
            x, y = pending.pop()
            for neighbor in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
                if neighbor in changed:
                    changed.remove(neighbor)
                    pending.append(neighbor)
                    component.append(neighbor)
        xs, ys = zip(*component)
        box = (bounds[0] + min(xs) * _TILE, bounds[1] + min(ys) * _TILE,
               min(bounds[2], bounds[0] + (max(xs) + 1) * _TILE),
               min(bounds[3], bounds[1] + (max(ys) + 1) * _TILE))
        regions.append(_padded(box, bounds))
    return regions


def _complete_regions(regions, detections, bounds):
    """Close over whole old lines and overlapping crops before replacing results."""
    regions = list(regions)
    while True:
        previous = list(regions)
        for index, region in enumerate(regions):
            for detection in detections:
                if _intersects(region, detection.bbox):
                    region = _union(region, _padded(detection.bbox, bounds))
            regions[index] = region
        merged = []
        for region in regions:
            for index, other in enumerate(merged):
                if _intersects(region, other):
                    merged[index] = _union(region, other)
                    break
            else:
                merged.append(region)
        regions = merged
        if regions == previous:
            return sorted(regions)


def _grow_edges(box, detections, bounds):
    """A new or extended line at a crop edge needs more context before merging."""
    x0, y0, x1, y1 = box
    step_x, step_y = max(_TILE, x1 - x0), max(_TILE, y1 - y0)
    for detection in detections:
        a, b, c, d = detection.bbox
        if a < box[0] + _PAD:
            x0 = max(bounds[0], box[0] - step_x)
        if b < box[1] + _PAD:
            y0 = max(bounds[1], box[1] - step_y)
        if c > box[2] - _PAD:
            x1 = min(bounds[2], box[2] + step_x)
        if d > box[3] - _PAD:
            y1 = min(bounds[3], box[3] + step_y)
    return x0, y0, x1, y1


class _FastDetector(RapidOCRDetector):
    """The existing explicit local CPU models, without small-crop enlargement.

    RapidOCR 3.10.0 creates models lazily. Configure its detector before the first
    call; one max-side engine serves both full images and crops. Padding to stride
    32 avoids rounding a small input up inside the detector, without scaling text.
    """

    def __init__(self):
        threads = os.environ.get("POCKET_OCR_THREADS")
        if threads is not None and threads not in tuple(str(n) for n in range(1, 9)):
            raise ValueError("POCKET_OCR_THREADS must be an integer 1..8")
        super().__init__()
        if threads is not None:
            self._engine.cfg.EngineConfig.onnxruntime.intra_op_num_threads = int(threads)
        self._engine.use_cls = False
        self._engine.cfg.Global.use_cls = False
        self._engine.cfg.Global.use_preprocess_img = False
        self._engine.cfg.Global.use_vertical_padding = False
        self._engine.cfg.Det.limit_type = "max"
        self._engine.cfg.Det.limit_side_len = 1920

    def __call__(self, image):
        from PIL import Image

        width, height = image.size
        padded = Image.new("RGB", (((width + 31) // 32) * 32,
                                   ((height + 31) // 32) * 32), "white")
        try:
            padded.paste(image, (0, 0))
            result = []
            for detection in super().__call__(padded):
                x0, y0, x1, y1 = detection.bbox
                box = (max(0, x0), max(0, y0), min(width, x1), min(height, y1))
                if box[0] < box[2] and box[1] < box[3]:
                    result.append(Detection(detection.text, box, detection.confidence))
            return result
        finally:
            padded.close()


def _order(detection):
    return (*detection.bbox[1::-1], detection.bbox[3], detection.bbox[2],
            detection.text, -detection.confidence)


def _roi_box(image, roi):
    _validate_rgb_image(image)
    if roi is None:
        return (0, 0, image.width, image.height)
    if (not isinstance(roi, (tuple, list)) or len(roi) != 4
            or any(type(v) is not int for v in roi)):
        raise ValueError("roi must be integer pixel x, y, width, height")
    x, y, width, height = roi
    if x < 0 or y < 0 or width < 1 or height < 1 or x + width > image.width or y + height > image.height:
        raise ValueError("roi is outside the image")
    return (x, y, x + width, y + height)


class TextReader:
    """Read full-resolution pixels; all returned boxes use full-image coordinates."""

    def __init__(self, detector_factory=None, *, max_lines=400):
        if type(max_lines) is not int or not 1 <= max_lines <= MAX_DETECTIONS:
            raise ValueError("max_lines must be between 1 and 1000")
        self.max_lines = max_lines
        self._factory = _FastDetector if detector_factory is None else detector_factory
        self._detector = None
        self._lock = threading.Lock()
        self._cache_key = None
        self._tiles = ()
        self._detections = ()
        self._truncated = False

    def _get_detector(self):
        if self._detector is None:
            self._detector = self._factory()
        return self._detector

    def read_line(self, image) -> tuple[Detection, ...]:
        """Read a tight RGB crop of one upright line without changing the region cache.

        The result box describes the crop extent. Use region OCR for text localization.
        """
        _validate_rgb_image(image)
        with self._lock:
            line_reader = getattr(self._get_detector(), "read_line", None)
            if not callable(line_reader):
                raise PerceptionError("local text detector does not support single-line OCR",
                                      "perception_unavailable")
            return line_reader(image)

    def _detect(self, image, box):
        detector = self._get_detector()
        crop = image.crop(box)
        try:
            result = []
            for count, detection in enumerate(detector(crop), 1):
                if count > MAX_DETECTIONS:
                    raise PerceptionError("detector candidate limit exceeded")
                detection = _validate_detection(detection, crop.width, crop.height)
                if not detection.text.strip():
                    continue
                x0, y0, x1, y1 = detection.bbox
                result.append(Detection(detection.text[:MAX_TEXT_CHARS],
                                        (x0 + box[0], y0 + box[1], x1 + box[0], y1 + box[1]),
                                        detection.confidence))
            return result
        except PerceptionError:
            raise
        except Exception:
            raise PerceptionError("local text detector failed") from None
        finally:
            crop.close()

    def read(self, image, *, roi=None, binding=None) -> tuple[Detection, ...]:
        """Read pixels without overlays; serialize inference and cache publication.

        Cache scope is the last binding, image size and ROI. Changing any of them
        performs a cold read. Callers must not mutate the input during a read.
        Failed reads leave the previous cache intact and never publish partial OCR.
        """
        box = _roi_box(image, roi)
        hash(binding)  # Fail before inference for a non-hashable binding.
        with self._lock:
            key = (binding, image.size, box, self.max_lines)
            tiles = _tile_map(image, box)
            if key == self._cache_key and tiles == self._tiles:
                return self._detections
            if key != self._cache_key or self._truncated:
                detections = self._detect(image, box)
            else:
                regions = _complete_regions(_changed_regions(self._tiles, tiles, box),
                                            self._detections, box)
                # Re-run edge crops with more context; dimensions at least double
                # each time. Bounded fallback is preferable to incomplete lines.
                previous_batches = {}
                for attempt in range(17):
                    if attempt == 16:
                        regions = [box]
                    # Other regions may grow while this exact crop stays fixed.
                    # Reuse only within this read; discard superseded rectangles.
                    current_batches = {
                        region: previous_batches[region] if region in previous_batches
                        else self._detect(image, region) for region in regions
                    }
                    batches = list(current_batches.values())
                    previous_batches = current_batches
                    grown = _complete_regions(
                        [_grow_edges(region, batch, box) for region, batch in zip(regions, batches)],
                        self._detections, box)
                    if grown == regions:
                        break
                    regions = grown
                detections = [d for d in self._detections
                              if not any(_intersects(d.bbox, region) for region in regions)]
                detections.extend(d for batch in batches for d in batch)
            result = sorted(set(detections), key=_order)
            self._cache_key, self._tiles = key, tiles
            self._truncated = len(result) > self.max_lines
            self._detections = tuple(result[:self.max_lines])
            return self._detections


@dataclass(frozen=True)
class TextMatch:
    """One selected span; ``matches`` counts all spans at the winning priority."""

    text: str
    bbox: tuple[float, float, float, float]
    point: tuple[int, int]
    matches: int
    priority: str


def _normalized(text):
    """Normalize Unicode/case/space while retaining original character spans."""
    chars, spans = [], []
    index = 0
    while index < len(text):
        end = index + 1
        while end < len(text) and unicodedata.combining(text[end]):
            end += 1
        for char in unicodedata.normalize("NFKC", text[index:end]).casefold():
            if char.isspace():
                if chars and chars[-1] != " ":
                    chars.append(" ")
                    spans.append((index, end))
                elif chars:
                    spans[-1] = (spans[-1][0], end)
            else:
                chars.append(char)
                spans.append((index, end))
        index = end
    if chars and chars[-1] == " ":
        chars.pop()
        spans.pop()
    return "".join(chars), spans


def _alternatives(pattern):
    if not isinstance(pattern, str):
        raise ValueError("pattern must be nonempty text")
    alternatives, current = [], []
    index = 0
    while index < len(pattern):
        char = pattern[index]
        if char == "\\" and index + 1 < len(pattern) and pattern[index + 1] in ("|", "\\"):
            index += 1
            current.append(pattern[index])
        elif char == "|":
            alternatives.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    alternatives.append("".join(current))
    result = [_normalized(text)[0] for text in alternatives]
    if any(not text for text in result):
        raise ValueError("pattern alternatives must be nonempty")
    return tuple(dict.fromkeys(result))


def _matching_spans(text, query, exact):
    if text == query:
        return [(0, 0, len(text))]
    if exact:
        return []
    words = list(re.finditer(r"(?<!\w)" + re.escape(query) + r"(?!\w)", text))
    if words:
        return [(1, match.start(), match.end()) for match in words]
    substrings = list(re.finditer(re.escape(query), text))
    if substrings:
        return [(2, match.start(), match.end()) for match in substrings]
    tokens = list(re.finditer(r"\S+", text))
    count = len(query.split())
    windows = {(tokens[i].start(), tokens[i + count - 1].end())
               for i in range(len(tokens) - count + 1)}
    if text:
        windows.add((0, len(text)))
    return [(3, start, end) for start, end in sorted(windows)
            if SequenceMatcher(None, text[start:end], query, autojunk=False).ratio() >= 0.85]


def find_text(detections, pattern, *, region=None, nth=1, exact=False) -> TextMatch | None:
    """Select a span by exact/words/substring/fuzzy priority, then reading order.

    ``region`` is pixel ``(x, y, width, height)`` and filters span centers. ``nth``
    is one-based among the winning priority; an absent or out-of-range match is
    None. Accents are preserved (including canonically equivalent Unicode).
    Boxes estimate horizontal character positions, not glyph-level grounding.
    exact=True accepts only a complete normalized OCR line.
    """
    if type(nth) is not int or nth < 1:
        raise ValueError("nth must be a positive integer")
    queries = _alternatives(pattern)
    if region is not None:
        if (not isinstance(region, (tuple, list)) or len(region) != 4
                or any(isinstance(v, bool) or not isinstance(v, (int, float))
                       or not math.isfinite(v) for v in region)
                or min(region[:2]) < 0 or min(region[2:]) <= 0):
            raise ValueError("region must be pixel x, y, width, height")
        rx, ry, rw, rh = region
    candidates = {}
    for detection in detections:
        text, spans = _normalized(detection.text)
        for query in queries:
            for priority, start, end in _matching_spans(text, query, exact):
                original_start, original_end = spans[start][0], spans[end - 1][1]
                x0, y0, x1, y1 = detection.bbox
                scale = (x1 - x0) / len(detection.text)
                box = (x0 + original_start * scale, y0,
                       x0 + original_end * scale, y1)
                cx, cy = (box[0] + box[2]) / 2, (y0 + y1) / 2
                if region is not None and not (rx <= cx < rx + rw and ry <= cy < ry + rh):
                    continue
                key = (detection.bbox, original_start, original_end)
                value = (priority, box, detection.text[original_start:original_end])
                if key not in candidates or priority < candidates[key][0]:
                    candidates[key] = value
    if not candidates:
        return None
    priority = min(value[0] for value in candidates.values())
    winners = sorted((value for value in candidates.values() if value[0] == priority),
                     key=lambda value: (value[1][1], value[1][0], value[1][3], value[1][2], value[2]))
    if nth > len(winners):
        return None
    _, box, text = winners[nth - 1]
    point = (math.floor((box[0] + box[2]) / 2), math.floor((box[1] + box[3]) / 2))
    return TextMatch(text, box, point, len(winners), ("exact", "words", "substring", "fuzzy")[priority])
