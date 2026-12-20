# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The overlay_review authors.
# Licensed under the MIT License; the full text is in the LICENSE file next to this module.
"""Render one screenshot plus overlay geometry as a single, self-contained, safe HTML page.

The page lets a human review a proposed mouse or keyboard action. It contains no
JavaScript and no external resources, and it carries a strict Content-Security-Policy.
``render_review_html`` is pure: no file, network, clock or random access. Standard library only.
"""
from __future__ import annotations

import base64
import html
import math
import struct
import unicodedata
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

__all__ = ["Point", "Box", "Drag", "ReviewInputError", "render_review_html",
           "STYLES", "ALLOWED_MIMES", "TEXT_KEYS", "CSP"]
__version__ = "0.1.0"

STYLES = ("normal", "model_guess", "warning")
ALLOWED_MIMES = ("image/png", "image/jpeg", "image/gif", "image/webp")
TEXT_KEYS = ("summary", "risk_reasons", "digest", "expires", "labels")
CSP = ("default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
       "base-uri 'none'; form-action 'none'")
MAX_SIDE = 32768
MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_OVERLAYS = 256
MAX_TEXT = 4000
MAX_LABEL = 200
MAX_LIST = 64

_COLORS = {"normal": "#00e5ff", "model_guess": "#ff4fd8", "warning": "#ff3b30"}
_MAGIC = {"image/png": (b"\x89PNG\r\n\x1a\n",), "image/jpeg": (b"\xff\xd8\xff",),
          "image/gif": (b"GIF87a", b"GIF89a"), "image/webp": (b"RIFF",)}
_NEUTRALIZE = ("Cc", "Cf", "Cs", "Zl", "Zp")  # controls, bidi/format, surrogates, separators


class ReviewInputError(ValueError):
    """Raised for any invalid input: geometry, types, styles, MIME type, image or texts."""


@dataclass(frozen=True)
class Point:
    """A single position (x, y) in image pixels; drawn as a crosshair and dot."""
    x: float
    y: float
    label: str = ""
    style: str = "normal"


@dataclass(frozen=True)
class Box:
    """A half-open pixel rectangle: covers x0 <= x < x1 and y0 <= y < y1."""
    x0: float
    y0: float
    x1: float
    y1: float
    label: str = ""
    style: str = "normal"


@dataclass(frozen=True)
class Drag:
    """A drag from (from_x, from_y) to (to_x, to_y); drawn as an arrow."""
    from_x: float
    from_y: float
    to_x: float
    to_y: float
    label: str = ""
    style: str = "normal"


_KINDS = {"point": Point, "box": Box, "drag": Drag}


def _neutralize(s: str, multiline: bool = False) -> str:
    """Replace control, bidi/format, surrogate and line-separator characters by a visible tag."""
    out = []
    for ch in s:
        if multiline and ch in "\n\t":
            out.append(ch)
        elif unicodedata.category(ch) in _NEUTRALIZE:
            out.append(f"[U+{ord(ch):04X}]")
        else:
            out.append(ch)
    return "".join(out)


def _esc(s: str, multiline: bool = False) -> str:
    """Escape untrusted text for both HTML element content and quoted attribute values."""
    return html.escape(_neutralize(s, multiline), quote=True)


def _n(v: float) -> str:
    """Deterministic, compact number formatting for SVG attributes."""
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _text(value: Any, what: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise ReviewInputError(f"{what} must be a string")
    if len(value) > limit:
        raise ReviewInputError(f"{what} is longer than {limit} characters")
    return value


def _check_image(data: Any, mime: Any, w: Any, h: Any) -> bytes:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ReviewInputError("image_bytes must be bytes")
    data = bytes(data)
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ReviewInputError("image_bytes is empty or too large")
    if not isinstance(mime, str) or mime not in ALLOWED_MIMES:
        raise ReviewInputError(f"mime must be one of {', '.join(ALLOWED_MIMES)}")
    if not data.startswith(_MAGIC[mime]) or (mime == "image/webp" and data[8:12] != b"WEBP"):
        raise ReviewInputError("image bytes do not match the declared mime type")
    for name, v in (("width", w), ("height", h)):
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= MAX_SIDE:
            raise ReviewInputError(f"{name} must be an int between 1 and {MAX_SIDE}")
    dims = None
    if mime == "image/png" and len(data) >= 24 and data[12:16] == b"IHDR":
        dims = struct.unpack(">II", data[16:24])
    elif mime == "image/gif" and len(data) >= 10:
        dims = struct.unpack("<HH", data[6:10])
    if dims is not None and dims != (w, h):
        raise ReviewInputError(f"image header says {dims[0]}x{dims[1]}, not {w}x{h}")
    return data


def _check_texts(texts: Any) -> dict:
    texts = {} if texts is None else texts
    if not isinstance(texts, Mapping):
        raise ReviewInputError("texts must be a mapping")
    unknown = sorted(repr(k)[:40] for k in texts if k not in TEXT_KEYS)
    if unknown:
        raise ReviewInputError("unknown texts keys: " + ", ".join(unknown))
    out = {k: _text(texts.get(k, ""), f"texts[{k!r}]") for k in ("summary", "digest", "expires")}
    for k in ("risk_reasons", "labels"):
        v = texts.get(k, ())
        if not isinstance(v, (list, tuple)) or len(v) > MAX_LIST:
            raise ReviewInputError(f"texts[{k!r}] must be a list of at most {MAX_LIST} strings")
        out[k] = [_text(s, f"texts[{k!r}][{j}]") for j, s in enumerate(v)]
    return out


def _coerce(item: Any, i: int):
    if isinstance(item, (Point, Box, Drag)):
        return item
    if isinstance(item, Mapping):
        data = dict(item)
        kind = data.pop("type", None)
        cls = _KINDS.get(kind) if isinstance(kind, str) else None
        if cls is None:
            raise ReviewInputError(f"overlay {i}: unknown overlay type {str(kind)[:40]!r}")
        try:
            return cls(**data)
        except TypeError as exc:
            raise ReviewInputError(f"overlay {i}: missing or unknown fields for {kind}") from exc
    raise ReviewInputError(f"overlay {i}: unknown overlay type {type(item).__name__}")


def _coord(v: Any, limit: int, name: str, i: int, inclusive: bool) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ReviewInputError(f"overlay {i}: {name} must be a number")
    try:
        f = float(v)
    except OverflowError:
        raise ReviewInputError(f"overlay {i}: {name} is not finite") from None
    if not math.isfinite(f):
        raise ReviewInputError(f"overlay {i}: {name} is not finite")
    if f < 0 or f > limit or (f == limit and not inclusive):
        raise ReviewInputError(f"overlay {i}: {name}={_n(f)} is outside the image")
    return f


def _validate(ov, i: int, w: int, h: int):
    label = _text(ov.label, f"overlay {i} label", MAX_LABEL)
    if not isinstance(ov.style, str) or ov.style not in STYLES:
        raise ReviewInputError(f"overlay {i}: style must be one of {', '.join(STYLES)}")
    if isinstance(ov, Point):
        return "point", (_coord(ov.x, w, "x", i, False), _coord(ov.y, h, "y", i, False)), label, ov.style
    if isinstance(ov, Box):
        g = (_coord(ov.x0, w, "x0", i, False), _coord(ov.y0, h, "y0", i, False),
             _coord(ov.x1, w, "x1", i, True), _coord(ov.y1, h, "y1", i, True))
        if g[2] <= g[0] or g[3] <= g[1]:
            raise ReviewInputError(f"overlay {i}: box needs x0 < x1 and y0 < y1")
        return "box", g, label, ov.style
    g = (_coord(ov.from_x, w, "from_x", i, False), _coord(ov.from_y, h, "from_y", i, False),
         _coord(ov.to_x, w, "to_x", i, False), _coord(ov.to_y, h, "to_y", i, False))
    if g[:2] == g[2:]:
        raise ReviewInputError(f"overlay {i}: drag has zero length")
    return "drag", g, label, ov.style


def _shape(kind: str, g: tuple, u: float):
    """Return (SVG markup without colours, badge anchor point) for one overlay."""
    if kind == "point":
        x, y = g
        c = u * 3
        return (f'<line x1="{_n(x - c)}" y1="{_n(y)}" x2="{_n(x + c)}" y2="{_n(y)}"/>'
                f'<line x1="{_n(x)}" y1="{_n(y - c)}" x2="{_n(x)}" y2="{_n(y + c)}"/>'
                f'<circle cx="{_n(x)}" cy="{_n(y)}" r="{_n(u * 0.8)}"/>'), (x + c, y - c)
    if kind == "box":
        x0, y0, x1, y1 = g
        return (f'<rect x="{_n(x0)}" y="{_n(y0)}" width="{_n(x1 - x0)}" height="{_n(y1 - y0)}"'
                f' fill="none"/>'), (x0, y0)
    fx, fy, tx, ty = g
    length = math.hypot(tx - fx, ty - fy)
    dx, dy = (tx - fx) / length, (ty - fy) / length
    hl = min(u * 3, length * 0.5)
    hw = hl * 0.5
    bx, by = tx - dx * hl, ty - dy * hl
    pts = ((tx, ty), (bx - dy * hw, by + dx * hw), (bx + dy * hw, by - dx * hw))
    return (f'<line x1="{_n(fx)}" y1="{_n(fy)}" x2="{_n(bx)}" y2="{_n(by)}"/>'
            f'<polygon points="{" ".join(f"{_n(a)},{_n(b)}" for a, b in pts)}"/>'
            f'<circle cx="{_n(fx)}" cy="{_n(fy)}" r="{_n(u * 0.6)}"/>'), (fx, fy)


def _coords(kind: str, g: tuple) -> str:
    def p(x, y):
        return f"({_n(x)}, {_n(y)})"
    if kind == "point":
        return p(*g)
    if kind == "box":
        return f"{p(g[0], g[1])} &ndash; {p(g[2], g[3])}, {_n(g[2] - g[0])}&times;{_n(g[3] - g[1])} px"
    return f"{p(g[0], g[1])} &rarr; {p(g[2], g[3])}"


_CSS = """:root{color-scheme:dark}
body{margin:0;padding:16px;background:#111;color:#eee;font:15px/1.45 system-ui,sans-serif}
h1{font-size:19px;margin:0 0 6px}h2{font-size:15px;margin:12px 0 4px}
.summary,.notes li,.meta code{white-space:pre-wrap;overflow-wrap:anywhere}
.risk{border-left:4px solid #ff3b30;padding:2px 12px;background:#2a1414}
.meta code,.meta dd{overflow-wrap:anywhere}.meta dt{font-weight:bold}.meta dd{margin:0 0 4px}
.guess-note{border-left:4px dashed #ff4fd8;padding:6px 12px;background:#2a1426}
.zr{position:absolute;opacity:0;pointer-events:none}
.zl{margin:10px 0}.zl label{border:1px solid #555;padding:2px 10px;margin-right:4px;cursor:pointer}
#z-fit:checked~.zl .l-fit,#z-1:checked~.zl .l-1,#z-2:checked~.zl .l-2{background:#335}
.stage{overflow:auto;max-height:85vh;border:1px solid #333;background:#000}
.frame{position:relative;width:100%;max-width:@W@px;line-height:0}
#z-1:checked~.stage .frame{width:@W@px;max-width:none}
#z-2:checked~.stage .frame{width:@W2@px;max-width:none}
#z-2:checked~.stage .frame img{image-rendering:pixelated}
.frame img{display:block;width:100%;height:auto}
.frame svg{position:absolute;left:0;top:0;width:100%;height:100%;overflow:hidden}
.legend{list-style:none;padding:0}.legend li{margin:3px 0;overflow-wrap:anywhere}
.sw{display:inline-block;width:24px;height:0;border-top:3px solid;vertical-align:middle;margin-right:6px}
.sw-normal{border-color:#00e5ff}.sw-model_guess{border-top-style:dashed;border-color:#ff4fd8}
.sw-warning{border-color:#ff3b30;border-top-width:5px}
.tag{font-size:12px;padding:0 6px;border-radius:8px;margin-left:6px;color:#000}
.tag-model_guess{background:#ff4fd8}.tag-warning{background:#ff3b30}
footer{margin-top:16px;color:#aaa;font-size:13px}"""


def render_review_html(image_bytes: bytes, mime: str, width: int, height: int,
                       overlays: Sequence[Any], texts: Mapping[str, Any]) -> str:
    """Return one self-contained HTML review page. Raises ReviewInputError on invalid input.

    overlays: list of Point / Box / Drag, or mappings with "type" in {"point", "box", "drag"}
    and the same field names. texts: mapping with optional keys summary, risk_reasons (list),
    digest, expires and labels (list). Every string is treated as untrusted and escaped.
    """
    data = _check_image(image_bytes, mime, width, height)
    t = _check_texts(texts)
    if not isinstance(overlays, (list, tuple)) or len(overlays) > MAX_OVERLAYS:
        raise ReviewInputError(f"overlays must be a list of at most {MAX_OVERLAYS} items")
    items = [_validate(_coerce(o, i), i, width, height) for i, o in enumerate(overlays, 1)]
    w, h = width, height
    u = max(max(w, h) / 200.0, 1.0)
    br = min(u * 2.4, w / 2.0, h / 2.0)
    shapes, badges, legend = [], [], []
    for i, (kind, g, label, style) in enumerate(items, 1):
        markup, (ax, ay) = _shape(kind, g, u)
        color = _COLORS[style]
        sw = u * (0.5 if style == "warning" else 0.35)
        dash = f' stroke-dasharray="{_n(sw * 4)} {_n(sw * 3)}"' if style == "model_guess" else ""
        shapes.append(f'<g class="halo" stroke="#000" fill="#000" stroke-opacity="0.6"'
                      f' stroke-width="{_n(sw * 2.4)}">{markup}</g>')
        shapes.append(f'<g class="st st-{style}" stroke="{color}" fill="{color}"'
                      f' stroke-width="{_n(sw)}"{dash}>{markup}</g>')
        cx, cy = min(max(ax, br), w - br), min(max(ay, br), h - br)
        mark = f"{i}?" if style == "model_guess" else str(i)
        fs = br * (1.1 if len(mark) == 1 else 0.75)
        badges.append(
            f'<g class="b"><title>#{i} {kind}: {_esc(label)}</title>'
            f'<circle class="badge" cx="{_n(cx)}" cy="{_n(cy)}" r="{_n(br * 0.9)}" fill="{color}"'
            f' stroke="#000" stroke-width="{_n(br * 0.1)}"/><text x="{_n(cx)}" y="{_n(cy)}"'
            f' font-size="{_n(fs)}" text-anchor="middle" dominant-baseline="central" fill="#000"'
            f' font-family="sans-serif" font-weight="bold">{mark}</text></g>')
        tag = {"model_guess": ' <span class="tag tag-model_guess">model guess</span>',
               "warning": ' <span class="tag tag-warning">warning</span>'}.get(style, "")
        legend.append(f'<li><span class="sw sw-{style}"></span>#{i} {kind} {_coords(kind, g)}'
                      f'{" &mdash; " + _esc(label) if label else ""}{tag}</li>')
    reasons = "".join(f"<li>{_esc(r, True)}</li>" for r in t["risk_reasons"]) or "<li>(none given)</li>"
    notes = "".join(f"<li>{_esc(x, True)}</li>" for x in t["labels"])
    guess = any(it[3] == "model_guess" for it in items)
    b64 = base64.b64encode(data).decode("ascii")
    css = _CSS.replace("@W2@", str(2 * w)).replace("@W@", str(w))
    parts = [
        "<!DOCTYPE html>", '<html lang="en"><head><meta charset="utf-8">',
        f'<meta http-equiv="Content-Security-Policy" content="{CSP}">',
        '<meta name="referrer" content="no-referrer">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Action review</title><style>{css}</style></head><body>",
        "<header><h1>Review proposed action</h1>",
        f'<p class="summary">{_esc(t["summary"], True) or "(no summary given)"}</p></header>',
        f'<section class="risk"><h2>Risk reasons</h2><ul>{reasons}</ul></section>',
        f'<dl class="meta"><dt>Digest</dt><dd><code>{_esc(t["digest"], True) or "(none)"}</code></dd>'
        f'<dt>Expires</dt><dd>{_esc(t["expires"]) or "(not set)"}</dd></dl>',
        ('<p class="guess-note">Contains <strong>model guess</strong> positions (dashed magenta,'
         ' badge with "?"). Check each one against the screenshot.</p>') if guess else "",
        '<section class="viewer">',
        '<input class="zr" type="radio" name="zoom" id="z-fit" checked>'
        '<input class="zr" type="radio" name="zoom" id="z-1">'
        '<input class="zr" type="radio" name="zoom" id="z-2">',
        '<div class="zl">Zoom: <label class="l-fit" for="z-fit">fit</label>'
        '<label class="l-1" for="z-1">1:1</label><label class="l-2" for="z-2">2&times;</label></div>',
        '<div class="stage"><div class="frame">',
        f'<img src="data:{mime};base64,{b64}" width="{w}" height="{h}" alt="Screenshot under review">',
        f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" role="img" aria-label="Overlays">'
        f'{"".join(shapes)}{"".join(badges)}</svg>',
        "</div></div></section>",
        f'<section><h2>Legend</h2><ul class="legend">{"".join(legend) or "<li>(no overlays)</li>"}</ul></section>',
        f'<section class="notes"><h2>Notes</h2><ul>{notes}</ul></section>' if notes else "",
        "<footer>Static review page: it performs no action. Approve or reject in the controlling"
        " tool, and check that the digest matches.</footer>",
        "</body></html>",
    ]
    return "\n".join(p for p in parts if p) + "\n"
