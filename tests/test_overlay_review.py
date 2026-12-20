# SPDX-License-Identifier: MIT
# Copyright (c) 2026 The overlay_review authors. See LICENSE.
"""Tests for overlay_review. Standard library only: python -m unittest -v"""
import re
import struct
import unittest
import zlib
from unittest import mock

from agent_kit.overlay_review import Box, Drag, Point, ReviewInputError, render_review_html


def tiny_png(w=8, h=6):
    """Build a valid grey RGB PNG in memory."""
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))
    raw = b"".join(b"\x00" + b"\x80\x80\x80" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


W, H = 8, 6
PNG = tiny_png()
EVIL = "\"'><script>alert(1)</script><img src=x onerror=alert(2)>&amp;"


def render(overlays=(), texts=None, png=PNG, w=W, h=H, mime="image/png"):
    ovs = list(overlays) if isinstance(overlays, (list, tuple)) else overlays
    return render_review_html(png, mime, w, h, ovs, texts or {})


class EscapingTests(unittest.TestCase):
    def test_html_injection_in_every_text_field(self):
        out = render([Point(1, 1, EVIL), Box(0, 0, 4, 4, EVIL), Drag(1, 1, 5, 5, EVIL)],
                     {"summary": EVIL, "digest": EVIL, "expires": EVIL,
                      "risk_reasons": [EVIL], "labels": [EVIL]})
        self.assertNotIn("<script", out.lower())
        self.assertEqual(out.count("<img"), 1)
        self.assertIn("&lt;script&gt;", out)
        self.assertIn("&quot;&#x27;&gt;", out)
        self.assertIn("&amp;amp;", out)
        self.assertEqual(out.count("&lt;script&gt;"), 3 * 2 + 5)  # legend+title per overlay, 5 texts

    def test_attribute_injection_cannot_break_out(self):
        out = render([Point(1, 1, "x\" onmouseover=\"bad' style='a")])
        self.assertNotIn('" onmouseover="', out)
        self.assertNotIn("' style='", out)
        self.assertIn("x&quot; onmouseover=&quot;bad&#x27; style=&#x27;a", out)
        self.assertIsNone(re.search(r"<[^>]*\son[a-z]+\s*=", out))

    def test_unicode_controls_are_neutralized_and_visible(self):
        bad = "a\u202eb\x00c\x1bd\u2066e\u200bf\u2028g\x7fh\x85i"
        out = render([Point(1, 1, bad)], {"summary": bad, "risk_reasons": [bad]})
        for ch in "\u202e\x00\x1b\u2066\u200b\u2028\x7f\x85":
            self.assertNotIn(ch, out)
        for tag in ("[U+202E]", "[U+0000]", "[U+001B]", "[U+2066]", "[U+200B]", "[U+2028]"):
            self.assertIn(tag, out)

    def test_newlines_kept_in_summary_only(self):
        out = render([Point(1, 1, "a\nb")], {"summary": "line1\nline2"})
        self.assertIn("line1\nline2", out)
        self.assertIn("a[U+000A]b", out)

    def test_lone_surrogate_is_safe_to_encode(self):
        render([Point(1, 1, "\ud800")], {"summary": "\udfff"}).encode("utf-8")


class ValidationTests(unittest.TestCase):
    def bad(self, overlays=(), texts=None, **kw):
        with self.assertRaises(ReviewInputError):
            render(overlays, texts, **kw)

    def test_points_outside_image(self):
        for x, y in ((W, 0), (0, H), (-1, 0), (0, -0.001), (W + 100, 1)):
            self.bad([Point(x, y)])
        render([Point(0, 0), Point(W - 0.5, H - 0.5)])

    def test_boxes(self):
        render([Box(0, 0, W, H)])
        for b in (Box(0, 0, W + 1, H), Box(0, 0, W, H + 0.5), Box(3, 0, 3, H),
                  Box(4, 0, 2, H), Box(-1, 0, 2, 2), Box(W, 0, W, 2)):
            self.bad([b])

    def test_drags(self):
        render([Drag(0, 0, W - 1, H - 1)])
        self.bad([Drag(0, 0, W, 1)])
        self.bad([Drag(2, 2, 2, 2)])

    def test_non_finite_and_non_numeric(self):
        for v in (float("nan"), float("inf"), float("-inf"), True, "3", None, 10 ** 400):
            self.bad([Point(v, 1)])
            self.bad([Box(0, 0, v, 2)])
            self.bad([Drag(1, 1, 2, v)])

    def test_unknown_overlay_types(self):
        for o in ({"type": "circle", "x": 1, "y": 1}, {"x": 1, "y": 1}, object(), "point",
                  {"type": "point", "x": 1, "y": 1, "radius": 3}, {"type": "box", "x0": 1},
                  {"type": ["point"], "x": 1, "y": 1}):
            self.bad([o])

    def test_mapping_overlays_accepted(self):
        out = render([{"type": "point", "x": 1, "y": 2, "label": "ok"},
                      {"type": "box", "x0": 0, "y0": 0, "x1": 2, "y1": 2, "style": "warning"},
                      {"type": "drag", "from_x": 0, "from_y": 0, "to_x": 3, "to_y": 3}])
        self.assertIn("#3 drag", out)

    def test_labels_styles_and_texts(self):
        self.bad([Point(1, 1, style="bold")])
        self.bad([Point(1, 1, style=None)])
        self.bad([Point(1, 1, label=5)])
        self.bad([Point(1, 1, label="x" * 201)])
        self.bad(texts={"summery": "typo"})
        self.bad(texts={"summary": 3})
        self.bad(texts={"risk_reasons": "not a list"})
        self.bad(texts={"labels": ["ok", None]})

    def test_image_and_dimensions(self):
        self.bad(mime="image/svg+xml")
        self.bad(mime="image/jpeg")          # PNG bytes with a JPEG mime type
        self.bad(png=b"")
        self.bad(png="not bytes")
        self.bad(w=9)                        # header says 8x6
        for w in (0, -1, 8.0, True, 10 ** 6):
            self.bad(w=w)
        self.bad(overlays="not a list")


def badges(out):
    pat = r'<circle class="badge" cx="([\d.]+)" cy="([\d.]+)" r="([\d.]+)"[^>]*stroke-width="([\d.]+)"'
    return [tuple(map(float, m)) for m in re.findall(pat, out)]


class GeometryTests(unittest.TestCase):
    def test_viewbox_equals_image_size(self):
        out = render([Point(1, 1)])
        self.assertEqual(out.count('viewBox="0 0 8 6"'), 1)
        self.assertIn('width="8" height="6"', out)
        self.assertIn('preserveAspectRatio="none"', out)
        big = render([Point(10, 10)], png=tiny_png(640, 480), w=640, h=480)
        self.assertIn('viewBox="0 0 640 480"', big)
        self.assertIn("max-width:640px", big)
        self.assertIn("width:1280px", big)  # CSS-only 2x zoom

    def test_shapes(self):
        out = render([Point(2, 3), Box(1, 2, 4, 4), Drag(1, 1, 6, 5)])
        self.assertIn('<rect x="1" y="2" width="3" height="2" fill="none"/>', out)
        self.assertEqual(out.count("<polygon"), 2)          # halo + coloured arrowhead
        self.assertIn('<line x1="-1" y1="3" x2="5" y2="3"/>', out)  # crosshair

    def test_badges_stay_inside_image(self):
        for w, h in ((W, H), (640, 480), (1, 1)):
            png = tiny_png(w, h)
            ovs = [Point(0, 0), Point(w - 0.01, h - 0.01), Point(w - 0.01, 0), Box(0, 0, w, h)]
            if w > 1:
                ovs.append(Drag(w - 1, h - 1, 0, 0))
            found = badges(render(ovs, png=png, w=w, h=h))
            self.assertEqual(len(found), len(ovs))
            for cx, cy, r, sw in found:
                edge = r + sw / 2
                self.assertGreaterEqual(cx - edge, 0)
                self.assertGreaterEqual(cy - edge, 0)
                self.assertLessEqual(cx + edge, w)
                self.assertLessEqual(cy + edge, h)

    def test_model_guess_is_distinct(self):
        out = render([Point(1, 1, "a"), Point(2, 2, "b", "model_guess")])
        self.assertIn("model guess", out)
        self.assertIn('class="st st-model_guess"', out)
        self.assertEqual(out.count("stroke-dasharray"), 1)
        self.assertIn(">2?</text>", out)
        self.assertNotIn("model guess", render([Point(1, 1, "a")]))


class SecurityTests(unittest.TestCase):
    def test_csp_meta_tag(self):
        out = render([Point(1, 1)])
        m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', out)
        self.assertIsNotNone(m)
        csp = [d.strip() for d in m.group(1).split(";")]
        for d in ("default-src 'none'", "img-src data:", "style-src 'unsafe-inline'"):
            self.assertIn(d, csp)
        self.assertNotIn("script-src", m.group(1))
        self.assertLess(m.start(), out.index("<style"))
        self.assertLess(m.start(), out.index("<title"))

    def test_no_script_and_no_external_resources(self):
        out = render([Point(1, 1, "a"), Box(0, 0, 3, 3), Drag(0, 0, 4, 4)],
                     {"summary": "click OK", "risk_reasons": ["r"], "digest": "abc", "labels": ["n"]})
        low = out.lower()
        for bad in ("<script", "javascript:", "http:", "https:", "url(", "@import", "<link",
                    "<iframe", "<object", "<embed", "<base", "<form", "xlink:href", "srcset"):
            self.assertNotIn(bad, low)
        self.assertIsNone(re.search(r"<[^>]*\son[a-z]+\s*=", out))
        refs = re.findall(r'\s(?:src|href)\s*=\s*"([^"]*)"', out)
        self.assertEqual(len(refs), 1)
        self.assertTrue(refs[0].startswith("data:image/png;base64,"))

    def test_hostile_urls_stay_text(self):
        out = render([Point(1, 1, 'javascript:alert(1)" href="https://evil.example/')])
        self.assertEqual(len(re.findall(r'\s(?:src|href)\s*=\s*"', out)), 1)
        self.assertIn("href=&quot;https://evil.example/", out)

    def test_deterministic_and_pure(self):
        ovs = [Point(1, 1, "a", "warning"), Box(0, 0, 4, 4, "b", "model_guess"), Drag(1, 1, 6, 5)]
        t1 = {"summary": "s", "digest": "d", "expires": "e", "risk_reasons": ["x"], "labels": ["y"]}
        t2 = dict(reversed(list(t1.items())))
        with mock.patch("builtins.open", side_effect=AssertionError("file access")), \
                mock.patch("socket.socket", side_effect=AssertionError("network access")):
            a, b = render(ovs, t1), render(ovs, t2)
        self.assertIsInstance(a, str)
        self.assertEqual(a, b)
        self.assertTrue(a.startswith("<!DOCTYPE html>"))


if __name__ == "__main__":
    unittest.main()
