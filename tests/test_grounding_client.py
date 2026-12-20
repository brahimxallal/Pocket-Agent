"""Synthetic-only tests; every test forbids opening a network socket."""
import base64
import io
import json
import struct
import unittest
import zlib
from dataclasses import FrozenInstanceError
from unittest.mock import patch
from urllib.error import URLError

import importlib
import importlib.util

import pytest
from PIL import Image


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import http.client
    import socket
    import urllib.request

    def forbidden(*args, **kwargs):
        pytest.fail("HTTP/DNS/socket use is forbidden in synthetic grounding tests")

    for name in ("socket", "create_connection", "getaddrinfo", "gethostbyname"):
        monkeypatch.setattr(socket, name, forbidden)
    monkeypatch.setattr(http.client.HTTPConnection, "connect", forbidden)
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", forbidden)
    monkeypatch.setattr(urllib.request, "urlopen", forbidden)


@pytest.fixture
def grounding():
    assert importlib.util.find_spec("agent_kit.grounding_client"), "grounding client contract is missing"
    return importlib.import_module("agent_kit.grounding_client")


def test_config_defaults_partial_invalid_and_canonical_provenance(grounding):
    g = grounding
    disabled = g.GroundingConfig()
    assert not disabled.enabled
    assert disabled.error_code == "grounding_disabled"
    assert (disabled.model_family, disabled.timeout) == ("qwen3-vl", 20)
    assert g.GroundingConfig(model_family="qwen3-vl", timeout=20).error_code == "grounding_disabled"
    for options in ({"model": "local"}, {"endpoint_url": "http://localhost/v1/chat/completions"},
                    {"model_family": "bad"}, {"timeout": 31}, {"model": ""},
                    {"model_family": "holo1.5"}, {"timeout": 10}):
        config = g.GroundingConfig(**options)
        assert not config.enabled
        assert config.error_code == "grounding_configuration_error"
    for endpoint, expected in (("http://localhost/v1/chat/completions", "127.0.0.1:80"),
                               ("https://[::1]/v1/chat/completions", "[::1]:443")):
        config = g.GroundingConfig(endpoint_url=endpoint, model="synthetic-model")
        assert config.enabled and config.error_code is None
        assert config.endpoint == expected


@pytest.mark.parametrize("timeout", [None, True, "20", 0, -1, 30.001, float("nan"), float("inf"), 10**400])
def test_config_timeout_bounds(grounding, timeout):
    config = grounding.GroundingConfig(endpoint_url="http://localhost/v1/chat/completions",
                                       model="local", timeout=timeout)
    assert config.error_code == "grounding_configuration_error"


@pytest.mark.parametrize("target,valid", [("é", True), ("🖱" * 200, True), ("x" * 201, False),
                                        ("", False), (" \t\n\u2003", False), (False, False), (None, False)])
@pytest.mark.parametrize("family", ["qwen3-vl", "holo2"])
def test_target_bounds_preserve_exact_accepted_query(grounding, target, valid, family):
    kwargs = dict(model="local", model_family=family, image_png=png(), target=target)
    if valid:
        assert grounding.build_request(**kwargs)["messages"][0]["content"][1]["text"].endswith(target)
    else:
        with pytest.raises(ValueError):
            grounding.build_request(**kwargs)


@pytest.mark.parametrize("family", ["qwen3-vl", "holo2"])
def test_bounded_reads_and_sanitized_transport_errors(grounding, monkeypatch, family):
    g = grounding
    options = dict(endpoint_url="http://localhost/v1/chat/completions", model="local", timeout=20,
                   model_family=family, image_png=png(), target="button",
                   original_width=40, original_height=20)
    for failure, code in ((TimeoutError("SYNTHETIC_PRIVATE_BODY"), "grounding_timeout"),
                          (URLError("SYNTHETIC_PRIVATE_URL"), "grounding_unavailable")):
        attempts = []
        def transport(*args):
            attempts.append(1)
            raise failure
        with pytest.raises(g.GroundingError) as caught:
            g.ground_element(**options, transport=transport)
        assert caught.value.code == code and attempts == [1]
        assert "SYNTHETIC_PRIVATE" not in str(caught.value)


@pytest.mark.parametrize("response", [b'{"choices":[],"choices":[]}', b'x' * 65537,
    b'{"choices":[{"finish_reason":"length","message":{"content":"x"}}]}'], ids=["duplicate", "oversized", "incomplete"])
@pytest.mark.parametrize("family", ["qwen3-vl", "holo2"])
def test_invalid_envelopes_return_static_error(grounding, response, family):
    with pytest.raises(grounding.GroundingError) as caught:
        grounding.ground_element(endpoint_url="http://localhost/v1/chat/completions", model="local",
            timeout=20, model_family=family, image_png=png(), target="button",
            original_width=40, original_height=20, transport=lambda *args: response)
    assert caught.value.code == "grounding_invalid_response"


FRAMES = ((1920, 1080), (1080, 1920), (1366, 768), (3840, 2160))


def png(width=40, height=20):
    """Make a real, blank grayscale PNG without an imaging dependency."""
    def chunk(kind, data):
        return (struct.pack("!I", len(data)) + kind + data +
                struct.pack("!I", zlib.crc32(kind + data)))

    header = struct.pack("!IIBBBBB", width, height, 8, 0, 0, 0, 0)
    pixels = zlib.compress(bytes((width + 1) * height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) +
            chunk(b"IDAT", pixels) + chunk(b"IEND", b""))


def reply(x, y, family="qwen3-vl"):
    if family == "holo1.5":
        value = {"action": "click_absolute", "x": x, "y": y}
    elif family == "holo2":
        value = {"x": x, "y": y}
    else:
        value = {"point_2d": [x, y]}
    return json.dumps(value)


def completion(text):
    return json.dumps({"choices": [{"finish_reason": "stop", "message": {
        "role": "assistant", "content": text,
    }}]}).encode("utf-8")


def test_holo2_builds_exact_cookbook_prompt_without_resizing_and_disables_thinking(grounding):
    data = png(201, 99)  # Neither dimension is a multiple of 28.
    target = "the settings gear\n⚙ "
    body = grounding.build_request(model="local-holo2", model_family="holo2",
                                   image_png=data, target=target)
    schema = (
        "{'properties': {'x': {'description': 'The x coordinate, normalized between 0 and 1000.', "
        "'maximum': 1000, 'minimum': 0, 'title': 'X', 'type': 'integer'}, "
        "'y': {'description': 'The y coordinate, normalized between 0 and 1000.', "
        "'maximum': 1000, 'minimum': 0, 'title': 'Y', 'type': 'integer'}}, "
        "'required': ['x', 'y'], 'title': 'ClickCoordinates', 'type': 'object'}"
    )
    expected_prompt = (
        "Localize an element on the GUI image according to the provided target and output a click position.\n"
        "     * You must output a valid JSON following the format: " + schema +
        "\n     Your target is:\n" + target
    )
    assert body == {
        "model": "local-holo2", "temperature": 0.0, "max_tokens": 256, "stream": False,
        "chat_template_kwargs": {"enable_thinking": False, "thinking": False},
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {
                "url": "data:image/png;base64," + base64.b64encode(data).decode("ascii")}},
            {"type": "text", "text": expected_prompt},
        ]}],
    }


def test_holo2_configuration_is_optional_and_keeps_qwen_default(grounding):
    config = grounding.GroundingConfig(endpoint_url="http://localhost:8080/v1/chat/completions",
                                       model="local-holo2", model_family="holo2")
    assert config.enabled and config.error_code is None
    assert config.endpoint == "127.0.0.1:8080"
    assert grounding.GroundingConfig(model_family="holo2").error_code == "grounding_configuration_error"
    default = grounding.GroundingConfig()
    assert default.model_family == "qwen3-vl" and default.error_code == "grounding_disabled"


@pytest.mark.parametrize("original", [*FRAMES, (10, 10), (1, 1)])
@pytest.mark.parametrize("coordinates", [(0, 0), (1000, 0), (0, 1000), (1000, 1000), (250, 750)])
def test_holo2_maps_inclusive_normalized_integers_to_original_image(grounding, original, coordinates):
    point = grounding.parse_reply(json.dumps(dict(zip(("x", "y"), coordinates))),
        model_family="holo2", original_width=original[0], original_height=original[1],
        image_width=201, image_height=99)
    expected = tuple(min(size - 1, int(value / 1000 * size + .5))
                     for size, value in zip(original, coordinates))
    assert (point.x, point.y) == expected
    assert point.model_family == "holo2"
    assert (point.original_width, point.original_height) == original
    assert (point.image_width, point.image_height) == (201, 99)
    assert not hasattr(point, "raw_reply") and not hasattr(point, "confidence")
    with pytest.raises(FrozenInstanceError):
        point.x = 1


@pytest.mark.parametrize("prefix", ["", "<think></think>", "<think>synthetic\nreasoning {x: 999}</think>\n"])
@pytest.mark.parametrize("opening", [None, "```", "```json"])
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_holo2_accepts_one_leading_thinking_block_before_optional_fence(grounding, prefix, opening, newline):
    body = '{"x":250,"y":750}'
    if opening is not None:
        body = opening + newline + body + newline + "```"
    point = grounding.parse_reply(" \t\n" + prefix + body + "\n\t ", model_family="holo2",
        original_width=1920, original_height=1080, image_width=201, image_height=99)
    assert (point.x, point.y) == (480, 810)


@pytest.mark.parametrize("body", [
    "", "null", "true", "123", "[]", '{"x":1}', '{"y":2}',
    '[{"x":1,"y":2}]', '[{"x":1,"y":2},{"x":3,"y":4}]',
    '{"x":1,"y":2} {"x":3,"y":4}', '{"x":1,"x":2,"y":3}',
    '{"x":1,"y":2,"label":"gear"}', '{"point_2d":[1,2]}',
    '{"action":"click_absolute","x":1,"y":2}',
    '{"x":true,"y":2}', '{"x":1,"y":false}', '{"x":"1","y":2}',
    '{"x":1,"y":null}', '{"x":1.0,"y":2}', '{"x":1,"y":2.5}',
    '{"x":1e2,"y":2}', '{"x":NaN,"y":2}', '{"x":1,"y":Infinity}',
    '{"x":-Infinity,"y":2}', '{"x":1e999,"y":2}',
    '{"x":-1,"y":2}', '{"x":1,"y":-1}', '{"x":1001,"y":2}',
    '{"x":1,"y":1001}', json.dumps({"x":10**400,"y":2}),
])
@pytest.mark.parametrize("wrapped", [False, True])
def test_holo2_rejects_noninteger_ambiguous_or_out_of_range_points(grounding, body, wrapped):
    if wrapped:
        body = "<think>synthetic reasoning</think>\n```json\n" + body + "\n```"
    with pytest.raises(ValueError):
        grounding.parse_reply(body, model_family="holo2", original_width=1920,
                             original_height=1080, image_width=201, image_height=99)


@pytest.mark.parametrize("body", [
    'Here: {"x":1,"y":2}', '{"x":1,"y":2} Done.',
    '<think>one</think><think>two</think>{"x":1,"y":2}',
    '<think>unclosed {"x":1,"y":2}', '</think>{"x":1,"y":2}',
    '<think><think>nested</think></think>{"x":1,"y":2}',
    'prose <think>one</think>{"x":1,"y":2}',
    '<think>one</think>prose {"x":1,"y":2}',
    '{"x":1,"y":2}<think>trailing</think>',
    '```json\n<think>inside fence</think>{"x":1,"y":2}\n```',
    '```json\n{"x":1,"y":2}\n```\n```json\n{"x":3,"y":4}\n```',
    '```\n```json\n{"x":1,"y":2}\n```\n```',
    '```json\n{"x":1,"y":2}', '```python\n{"x":1,"y":2}\n```',
])
def test_holo2_does_not_strip_other_prose_blocks_or_fences(grounding, body):
    with pytest.raises(ValueError):
        grounding.parse_reply(body, model_family="holo2", original_width=1920,
                             original_height=1080, image_width=201, image_height=99)


@pytest.mark.parametrize("family", ["qwen3-vl", "holo1.5"])
def test_thinking_block_tolerance_is_holo2_only(grounding, family):
    with pytest.raises(ValueError):
        grounding.parse_reply("<think>synthetic</think>" + reply(1, 2, family),
            model_family=family, original_width=1920, original_height=1080,
            image_width=1288, image_height=728)
    body = grounding.build_request(model="local", model_family=family, image_png=png(56, 28), target="gear")
    assert "chat_template_kwargs" not in body


class GroundingTests(unittest.TestCase):
    def setUp(self):
        global client
        assert importlib.util.find_spec("agent_kit.grounding_client"), "grounding client contract is missing"
        client = importlib.import_module("agent_kit.grounding_client")
        guard = patch("socket.socket", side_effect=AssertionError("network forbidden"))
        guard.start()
        self.addCleanup(guard.stop)

    def parse(self, text, family="qwen3-vl", original=(1920, 1080), image=(1288, 728)):
        return client.parse_reply(
            text, model_family=family, original_width=original[0],
            original_height=original[1], image_width=image[0], image_height=image[1],
        )

    def call(self, **overrides):
        options = dict(
            endpoint_url="http://127.0.0.1:8765/v1/chat/completions", timeout=2.5,
            model="local-model", model_family="qwen3-vl", image_png=png(),
            target="the synthetic square", original_width=1920, original_height=1080,
            transport=lambda request, timeout: completion(reply(250, 750)),
        )
        options.update(overrides)
        return client.ground_element(**options)

    def test_qwen_uses_original_dimensions_without_swapping_axes(self):
        for width, height in FRAMES:
            with self.subTest(frame=(width, height)):
                point = self.parse(reply(250, 750), original=(width, height), image=(56, 28))
                self.assertEqual(point.x, int(width * 0.25 + 0.5))
                self.assertEqual(point.y, int(height * 0.75 + 0.5))

    def test_holo_maps_both_axes_from_actual_model_image(self):
        for width, height in FRAMES:
            with self.subTest(frame=(width, height)):
                # Different scale on each axis catches accidental reuse of width.
                point = self.parse(reply(322, 182, "holo1.5"), "holo1.5",
                                   (width, height), (1288, 728))
                self.assertEqual(point.x, int(width / 4 + 0.5))
                self.assertEqual(point.y, int(height / 4 + 0.5))

    def test_round_trip_centres_and_four_corners(self):
        for width, height in FRAMES:
            image_w, image_h = 1288, 728
            points = ((0, 0), (width - 1, 0), (0, height - 1),
                      (width - 1, height - 1), (width / 2, height / 2))
            for family in ("qwen3-vl", "holo1.5"):
                for x, y in points:
                    with self.subTest(frame=(width, height), family=family, point=(x, y)):
                        scale_x, scale_y = (1000, 1000) if family == "qwen3-vl" else (image_w, image_h)
                        text = reply(x / width * scale_x, y / height * scale_y, family)
                        point = self.parse(text, family, (width, height), (image_w, image_h))
                        self.assertLessEqual(abs(point.x - x), 1)
                        self.assertLessEqual(abs(point.y - y), 1)

    def test_round_half_up_and_clamp_only_valid_boundary_rounding(self):
        for family in ("qwen3-vl", "holo1.5"):
            with self.subTest(family=family):
                point = self.parse(reply(250, 750, family), family, (10, 10), (1000, 1000))
                self.assertEqual((point.x, point.y), (3, 8))
                edge = 1000 if family == "qwen3-vl" else 999.99
                point = self.parse(reply(edge, edge, family), family, (10, 10), (1000, 1000))
                self.assertEqual((point.x, point.y), (9, 9))

    def test_one_pixel_frame(self):
        for family in ("qwen3-vl", "holo1.5"):
            point = self.parse(reply(0, 0, family), family, (1, 1), (1, 1))
            self.assertEqual((point.x, point.y), (0, 0))

    def test_result_is_frozen_records_geometry_and_retains_no_raw_text(self):
        text = " " * 210 + reply(500, 500)
        point = self.parse(text)
        self.assertIsInstance(point, client.GroundingPoint)
        self.assertEqual((point.original_width, point.original_height), (1920, 1080))
        self.assertEqual((point.image_width, point.image_height), (1288, 728))
        self.assertEqual(point.model_family, "qwen3-vl")
        self.assertFalse(hasattr(point, "raw_reply"))
        self.assertFalse(hasattr(point, "confidence"))
        with self.assertRaises(FrozenInstanceError):
            point.x = 1

    def test_qwen_accepts_one_native_point_with_optional_string_label(self):
        for label in (None, "", "synthetic square", "literal ``` in a label"):
            value = {"point_2d": [250, 750]}
            if label is not None:
                value["label"] = label
            for shape in (value, [value]):
                with self.subTest(label=label, shape=type(shape).__name__):
                    point = self.parse(json.dumps(shape))
                    self.assertEqual((point.x, point.y), (480, 810))

    def test_rejects_anything_except_one_native_qwen_point(self):
        invalid = (
            "", "null", "true", "123", "[]", '[{"x": 1, "y": 2}]',
            '{"x": 1, "y": 2}', '{"label": "square"}',
            '{"x": 1}', '{"x": 1, "y": 2, "z": 3}',
            '{"point_2d": [1, 2], "z": 3}', '{"bbox_2d": [1, 2, 3, 4]}',
            '{"point_2d": [1, 2], "bbox_2d": [1, 2, 3, 4]}',
            '{"point_2d": [1, 2], "point": [3, 4]}',
            '{"point_2d": [1, 2]} {"point_2d": [3, 4]}',
            '[{"point_2d": [1, 2]}, {"point_2d": [3, 4]}]',
            '[{"point_2d": [1, 2]}, null]', '[[{"point_2d": [1, 2]}]]',
            'Here: {"point_2d": [1, 2]}',
            '{"point_2d": []}', '{"point_2d": [1]}', '{"point_2d": [1, 2, 3]}',
            '{"point_2d": [[1, 2], [3, 4]]}', '{"point_2d": {"x": 1, "y": 2}}',
            '{"point_2d": "1,2"}', '{"point_2d": ["1", 2]}',
            '{"point_2d": [true, 2]}', '{"point_2d": [1, false]}',
            '{"point_2d": [1, null]}', '{"point_2d": [NaN, 2]}',
            '{"point_2d": [1, Infinity]}', '{"point_2d": [-Infinity, 2]}',
            '{"point_2d": [1e999, 2]}', '{"point_2d": [1, 2], "point_2d": [3, 4]}',
            '{"point_2d": [1, 2], "action": "click_absolute"}',
        )
        for text in invalid:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    self.parse(text)
        for label in (None, True, 1, [], {}, float("nan")):
            value = {"point_2d": [1, 2], "label": label}
            for shape in (value, [value]):
                with self.subTest(label=label, shape=type(shape).__name__), self.assertRaises(ValueError):
                    self.parse(json.dumps(shape))
        with self.assertRaises(ValueError):
            self.parse('{"point_2d": [1, 2], "label": "first", "label": "second"}')
        for value in (None, b'{"point_2d":[1,2]}', {"point_2d": [1, 2]}):
            with self.assertRaises(ValueError):
                self.parse(value)

    def test_accepts_exactly_one_bare_or_json_fence_for_both_families(self):
        for family in ("qwen3-vl", "holo1.5"):
            body = reply(250, 500, family)
            variants = [body]
            if family == "qwen3-vl":
                variants.append(json.dumps([{"point_2d": [250, 500], "label": "square"}]))
            for variant in variants:
                for opening in ("```", "```json"):
                    for newline in ("\n", "\r\n"):
                        text = " \t\n" + opening + newline + variant + newline + "```\n\t "
                        with self.subTest(family=family, opening=opening, newline=repr(newline)):
                            point = self.parse(text, family)
                            expected = self.parse(variant, family)
                            self.assertEqual((point.x, point.y), (expected.x, expected.y))
                            self.assertFalse(hasattr(point, "raw_reply"))

    def test_rejects_prose_partial_nested_or_multiple_fences(self):
        for family in ("qwen3-vl", "holo1.5"):
            body = reply(250, 500, family)
            fenced = "```json\n" + body + "\n```"
            invalid = (
                "Here is the point:\n" + fenced, fenced + "\nDone.",
                "Here: " + body, body + " Done.", fenced + "\n" + fenced,
                "```\n" + fenced + "\n```", "```json\n" + body, body + "\n```",
                "```python\n" + body + "\n```", "```json extra\n" + body + "\n```",
                "````json\n" + body + "\n````", "```json\n" + body + "\n````",
                "```json\nprose\n" + body + "\n```", "~~~json\n" + body + "\n~~~",
                "```json\n" + body + "\n" + body + "\n```",
            )
            for text in invalid:
                with self.subTest(family=family, text=text), self.assertRaises(ValueError):
                    self.parse(text, family)

    def test_fences_do_not_relax_point_validation(self):
        invalid = (
            ("qwen3-vl", '{"point_2d": [true, 2]}'),
            ("qwen3-vl", '[{"point_2d": [1, 2]}, {"point_2d": [3, 4]}]'),
            ("qwen3-vl", '{"point_2d": [1, 2], "bbox_2d": [1, 2, 3, 4]}'),
            ("holo1.5", '{"action": "click_absolute", "x": 1, "y": 728}'),
            ("holo1.5", '[{"action": "click_absolute", "x": 1, "y": 2}]'),
        )
        for family, body in invalid:
            with self.subTest(family=family, body=body), self.assertRaises(ValueError):
                self.parse("```json\n" + body + "\n```", family)

    def test_holo_requires_exact_action_and_point(self):
        invalid = (
            '{"x":1,"y":2}', '{"action":"type","x":1,"y":2}',
            '{"action":"click_absolute","x":"1","y":2}',
            '{"action":"click_absolute","x":1,"y":2,"button":"left"}',
            '{"action":"click_absolute","action":"click_absolute","x":1,"y":2}',
            '[{"action":"click_absolute","x":1,"y":2}]',
        )
        for text in invalid:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.parse(text, "holo1.5")

    def test_rejects_out_of_range_coordinates_before_rounding(self):
        for family, limits in (("qwen3-vl", (1000.01, 1000.01)), ("holo1.5", (1288, 728))):
            for x, y in ((-0.01, 0), (0, -0.01), (limits[0], 0), (0, limits[1]), (10**400, 0)):
                with self.subTest(family=family, point=(x, y)), self.assertRaises(ValueError):
                    self.parse(reply(x, y, family), family)

    def test_rejects_bad_dimensions_and_model_family(self):
        for dimensions in ((0, 1080), (-1, 1080), (1920, 0), (True, 1080), (1920.0, 1080)):
            with self.subTest(dimensions=dimensions):
                with self.assertRaises(ValueError):
                    self.parse(reply(1, 2), original=dimensions)
                with self.assertRaises(ValueError):
                    self.parse(reply(1, 2), image=dimensions)
        with self.assertRaises(ValueError):
            self.parse(reply(1, 2), family="unknown")

    def test_builds_deterministic_request_with_embedded_png(self):
        data = png(56, 28)
        for family in ("qwen3-vl", "holo1.5"):
            with self.subTest(family=family):
                body = client.build_request(model="local-alias", model_family=family,
                                            image_png=data, target="the square")
                self.assertEqual(body["model"], "local-alias")
                self.assertEqual(body["temperature"], 0)
                self.assertEqual(body["max_tokens"], 256)
                self.assertIs(body["stream"], False)
                content = body["messages"][0]["content"]
                self.assertEqual(content[0]["image_url"]["url"],
                                 "data:image/png;base64," + base64.b64encode(data).decode("ascii"))
                prompt = content[1]["text"]
                self.assertIn("the square", prompt)
                self.assertIn("1000" if family == "qwen3-vl" else "click_absolute", prompt)
                if family == "holo1.5":
                    self.assertIn("56", prompt)
                    self.assertIn("28", prompt)
                else:
                    self.assertIn('"point_2d"', prompt)
                    self.assertNotIn('"x":', prompt)

    def test_holo_rejects_unaligned_png_dimensions_before_transport(self):
        for width, height in ((1920, 1080), (56, 29), (57, 28), (1, 1)):
            image = png(width, height)
            with self.subTest(size=(width, height)):
                with self.assertRaisesRegex(ValueError, "multiples of 28"):
                    client.build_request(model="local-model", model_family="holo1.5",
                                         image_png=image, target="the square")
                with self.assertRaisesRegex(ValueError, "multiples of 28"):
                    self.call(model_family="holo1.5", image_png=image,
                              transport=lambda *args: self.fail("transport called"))

    def test_bad_request_inputs_are_rejected_before_transport(self):
        changes = ({"model_family": "other"}, {"model": ""}, {"target": " "},
                   {"image_png": b"not a png"}, {"image_png": png()[:20]},
                   {"image_png": "external-image-url"}, {"original_width": 0})
        for change in changes:
            with self.subTest(change=tuple(change)), self.assertRaises(ValueError):
                self.call(transport=lambda *args: self.fail("transport called"), **change)

    def test_call_uses_requested_endpoint_and_timeout_exactly_once(self):
        calls = []

        def fake(request, timeout):
            calls.append((request, timeout))
            return completion(reply(250, 750))

        point = self.call(transport=fake)
        self.assertEqual((point.x, point.y), (480, 810))
        self.assertEqual((point.image_width, point.image_height), (40, 20))
        self.assertEqual(len(calls), 1)
        request, timeout = calls[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:8765/v1/chat/completions")
        self.assertEqual(request.get_method(), "POST")
        self.assertGreater(timeout, 0)
        self.assertLessEqual(timeout, 2.5)  # Request preparation also consumes the deadline.
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(json.loads(request.data)["model"], "local-model")

    def test_holo_call_reads_encoded_image_dimensions(self):
        point = self.call(model_family="holo1.5", image_png=png(56, 28),
                          transport=lambda *args: completion(reply(14, 21, "holo1.5")))
        self.assertEqual((point.x, point.y), (480, 810))
        self.assertEqual((point.image_width, point.image_height), (56, 28))

    def test_accepts_only_exact_loopback_hosts_and_pins_localhost(self):
        for endpoint, expected in (
            ("http://127.0.0.1:8000/v1/chat/completions", "http://127.0.0.1:8000/v1/chat/completions"),
            ("https://[::1]:8000/v1/chat/completions", "https://[::1]:8000/v1/chat/completions"),
            ("http://localhost:8000/v1/chat/completions", "http://127.0.0.1:8000/v1/chat/completions"),
        ):
            with self.subTest(endpoint=endpoint):
                calls = []
                self.call(endpoint_url=endpoint, transport=lambda request, timeout: (
                    calls.append(request.full_url) or completion(reply(0, 0))))
                self.assertEqual(calls, [expected])

    def test_rejects_remote_or_ambiguous_endpoints_before_transport(self):
        endpoints = (
            "https://example.invalid/v1/chat/completions", "http://192.168.1.2/v1/chat/completions",
            "http://127.0.0.2/v1/chat/completions", "http://127.1/v1/chat/completions",
            "http://[::ffff:127.0.0.1]/v1/chat/completions", "http://localhost.evil/v1/chat/completions",
            "http://127.0.0.1@evil.invalid/v1/chat/completions", "http://user@127.0.0.1/v1/chat/completions",
            "http://127.0.0.1:0/v1/chat/completions", "http://127.0.0.1:65536/v1/chat/completions",
            "http://127.0.0.1:bad/v1/chat/completions", "http://[::1/v1/chat/completions",
            "file:///v1/chat/completions", "http://127.0.0.1/v1/other",
            "http://127.0.0.1/v1/chat/completions?redirect=1", "http://127.0.0.1/v1/chat/completions#x",
            " http://127.0.0.1/v1/chat/completions", "http://local\nhost/v1/chat/completions", None,
        )
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                self.call(endpoint_url=endpoint, transport=lambda *args: self.fail("transport called"))

    def test_timeout_is_required_positive_and_finite(self):
        for timeout in (None, 0, -1, True, "1", float("nan"), float("inf")):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                self.call(timeout=timeout, transport=lambda *args: self.fail("transport called"))
        with self.assertRaises(TypeError):
            client.ground_element()

    def test_no_retry_after_timeout_or_transport_failure(self):
        for failure in (TimeoutError("synthetic timeout"), URLError("synthetic error")):
            calls = []

            def fake(request, timeout):
                calls.append(request)
                raise failure

            with self.assertRaises(client.GroundingError):
                self.call(transport=fake)
            self.assertEqual(len(calls), 1)

    def test_rejects_invalid_or_ambiguous_completion_envelopes(self):
        invalid = (b"bad json", b"\xff", b"[]", b"{}", b'{"choices":[]}',
                   b'{"choices":[{},{}]}', b'{"choices":[null]}',
                   b'{"choices":[{"message":{"content":null}}]}',
                   b'{"choices":[{"message":{"content":[1,2]}}]}',
                   b"```json\n" + completion(reply(1, 2)) + b"\n```")
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.call(transport=lambda *args: data)
        for reason in ("length", "tool_calls", "content_filter"):
            envelope = json.loads(completion(reply(1, 2)))
            envelope["choices"][0]["finish_reason"] = reason
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                self.call(transport=lambda *args: json.dumps(envelope).encode())
        envelope = json.loads(completion(reply(1, 2)))
        envelope["choices"][0]["message"]["tool_calls"] = [{"function": "another point"}]
        with self.assertRaises(ValueError):
            self.call(transport=lambda *args: json.dumps(envelope).encode())

    def test_does_not_print_image_or_reply_on_success_or_failure(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("sys.stdout", stdout), patch("sys.stderr", stderr):
            self.call()
            with self.assertRaises(ValueError) as caught:
                self.call(transport=lambda *args: completion("private synthetic marker"))
        self.assertEqual(stdout.getvalue() + stderr.getvalue(), "")
        self.assertNotIn("private synthetic marker", str(caught.exception))


if __name__ == "__main__":
    unittest.main()


def timed_call(g, now, **updates):
    options = dict(endpoint_url="http://localhost:8765/v1/chat/completions", model="local",
        model_family="qwen3-vl", image_png=png(), target="button", original_width=40, original_height=20,
        clock=lambda: now[0])
    options.update(updates)
    return g.ground_element(**options)


@pytest.mark.parametrize("stage", ["transport", "parse"])
@pytest.mark.parametrize("family", ["qwen3-vl", "holo2"])
def test_total_default_deadline_discards_late_transport_or_parse(grounding, monkeypatch, stage, family):
    g, now = grounding, [0.0]
    attempts = []
    def transport(request, timeout):
        attempts.append(timeout)
        if stage == "transport":
            now[0] = 20
        return completion(reply(500, 500, family))
    if stage == "parse":
        parse = g.parse_reply
        def slow(*args, **kwargs):
            point = parse(*args, **kwargs)
            now[0] = 20
            return point
        monkeypatch.setattr(g, "parse_reply", slow)
    with pytest.raises(g.GroundingError) as caught:
        timed_call(g, now, model_family=family, transport=transport)
    assert caught.value.code == "grounding_timeout" and attempts == [20]


@pytest.mark.parametrize("family", ["qwen3-vl", "holo2"])
def test_client_caps_deadline_and_cancels_before_request(grounding, family):
    g, now = grounding, [25.0]
    calls = []
    timed_call(g, now, model_family=family, deadline=30, transport=lambda request, timeout: (
        calls.append(timeout) or completion(reply(0, 0, family))))
    assert calls == [5]
    with pytest.raises(g.GroundingCancelled):
        timed_call(g, now, model_family=family, cancelled=lambda: True,
                   transport=lambda *args: pytest.fail("must not send"))


class WireSocket:
    """In-memory byte socket: real HTTP framing, no real socket or listener."""

    def __init__(self, now, *, body=None, status=200, slow=None):
        self.now, self.slow = now, slow
        self.body = completion(reply(500, 500)) if body is None else body
        self.headers = (f"HTTP/1.1 {status} Synthetic\r\nContent-Length: {len(self.body)}\r\n"
                        "Location: https://example.invalid/private\r\nConnection: close\r\n\r\n").encode()
        self.data = self.headers + self.body
        self.position = 0
        self.sent = bytearray()
        self.closed = False
        self.connects = []
        self.read_sizes = []

    def setblocking(self, value):
        assert value is False

    def connect_ex(self, address):
        import errno
        self.connects.append(address)
        return errno.EINPROGRESS if self.slow == "connect" else 0

    def getsockopt(self, *args):
        return 0

    def send(self, data):
        self.sent.extend(data)
        if self.slow == "send":
            self.now[0] += 20
        return len(data)

    def recv(self, size):
        self.read_sizes.append(size)
        stage = "headers" if self.position < len(self.headers) else "body"
        if self.slow == stage:
            size = min(size, 1)
            self.now[0] += 1  # Idle timeout would permit this indefinite drip.
        data = self.data[self.position:self.position + size]
        self.position += len(data)
        return data

    def close(self):
        self.closed = True


def inject_wire(monkeypatch, wire, wait_hook=None):
    import select
    import socket
    sockets = []
    def factory(*args, **kwargs):
        sockets.append(wire)
        return wire
    def wait(readers, writers, errors, timeout):
        wire.now[0] += timeout
        if wait_hook:
            wait_hook()
        return ([], [], []) if wire.slow == "connect" else (readers, writers, [])
    monkeypatch.setattr(socket, "socket", factory)
    monkeypatch.setattr(select, "select", wait)
    return sockets


@pytest.mark.parametrize("stage", ["connect", "send", "headers", "body"])
@pytest.mark.parametrize("family", ["qwen3-vl", "holo2"])
def test_default_transport_has_total_deadline_and_closes_slow_io(grounding, monkeypatch, stage, family):
    now = [0.0]
    wire = WireSocket(now, slow=stage)
    sockets = inject_wire(monkeypatch, wire)
    with pytest.raises(grounding.GroundingError) as caught:
        timed_call(grounding, now, model_family=family)
    assert caught.value.code == "grounding_timeout"
    assert wire.closed and len(sockets) == 1 and len(wire.connects) == 1
    assert 20 <= now[0] < 20.1


@pytest.mark.parametrize("family", ["qwen3-vl", "holo2"])
def test_default_transport_pins_localhost_ignores_proxies_and_bounds_body(grounding, monkeypatch, family):
    now = [0.0]
    wire = WireSocket(now, body=completion(reply(500, 500, family)))
    inject_wire(monkeypatch, wire)
    monkeypatch.setenv("HTTP_PROXY", "http://example.invalid:9999")
    monkeypatch.setenv("HTTPS_PROXY", "http://example.invalid:9999")
    point = timed_call(grounding, now, model_family=family)
    assert (point.x, point.y) == (20, 10) and wire.closed
    assert wire.connects == [("127.0.0.1", 8765)]
    assert wire.sent.startswith(b"POST /v1/chat/completions HTTP/1.1\r\n")
    assert wire.sent.count(b"POST ") == 1 and b"example.invalid" not in wire.sent
    wire = WireSocket(now, body=b"x" * 70000)
    inject_wire(monkeypatch, wire)
    with pytest.raises(grounding.GroundingError) as caught:
        timed_call(grounding, now, model_family=family)
    assert caught.value.code == "grounding_invalid_response"
    assert wire.closed and wire.position <= len(wire.headers) + 65537
    assert max(wire.read_sizes) <= 65537


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308, 500])
def test_default_transport_never_follows_redirects_or_retries(grounding, monkeypatch, status):
    now = [0.0]
    wire = WireSocket(now, status=status)
    sockets = inject_wire(monkeypatch, wire)
    with pytest.raises(grounding.GroundingError) as caught:
        timed_call(grounding, now)
    assert caught.value.code == "grounding_unavailable"
    assert wire.closed and len(wire.connects) == len(sockets) == 1
    assert wire.sent.count(b"POST ") == 1


def test_default_transport_cancellation_closes_pending_io(grounding, monkeypatch):
    now, cancelled = [0.0], [False]
    wire = WireSocket(now, slow="connect")
    inject_wire(monkeypatch, wire, wait_hook=lambda: cancelled.__setitem__(0, True))
    with pytest.raises(grounding.GroundingCancelled):
        timed_call(grounding, now, cancelled=lambda: cancelled[0])
    assert wire.closed and now[0] <= .1 and not wire.sent


@pytest.mark.parametrize("mode", ["success", "timeout", "failure"])
def test_tls_uses_literal_host_and_cleans_up_handshake(grounding, monkeypatch, mode):
    import ssl
    now = [0.0]
    wire = WireSocket(now)
    inject_wire(monkeypatch, wire)
    handshakes = []
    def handshake():
        handshakes.append(1)
        if mode == "timeout":
            raise ssl.SSLWantReadError()
        if mode == "failure":
            raise OSError("SYNTHETIC_PRIVATE_TLS")
    wire.do_handshake = handshake
    class Context:
        def wrap_socket(self, sock, *, server_hostname, do_handshake_on_connect):
            assert sock is wire and server_hostname == "127.0.0.1"
            assert do_handshake_on_connect is False
            return sock
    monkeypatch.setattr(ssl, "create_default_context", lambda: Context())
    if mode == "success":
        assert timed_call(grounding, now, endpoint_url="https://localhost/v1/chat/completions").x == 20
    else:
        with pytest.raises(grounding.GroundingError) as caught:
            timed_call(grounding, now, endpoint_url="https://localhost/v1/chat/completions")
        assert caught.value.code == ("grounding_timeout" if mode == "timeout" else "grounding_unavailable")
        assert "SYNTHETIC_PRIVATE" not in str(caught.value) and not wire.sent
    assert wire.closed and wire.connects == [("127.0.0.1", 443)] and handshakes


def test_fragmented_http_body_reads_to_completion_without_retry(grounding, monkeypatch):
    now = [0.0]
    wire = WireSocket(now)
    recv = wire.recv
    wire.recv = lambda size: recv(min(size, 3))
    inject_wire(monkeypatch, wire)
    assert timed_call(grounding, now).x == 20
    assert wire.closed and len(wire.connects) == 1


@pytest.mark.parametrize("source,expected", [
    ((200, 100), (196, 112)), ((1, 1), (56, 56)), ((201, 99), (196, 112)),
    ((99, 201), (112, 196)), ((42, 70), (56, 84)), ((56, 56), (56, 56)),
    ((4096, 4096), (980, 980)), ((8192, 2048), (1988, 476)),
])
def test_holo_smart_resize_dimensions(grounding, source, expected):
    assert hasattr(grounding, "holo_image_size"), "Holo smart-resize contract is missing"
    sent = grounding.holo_image_size(*source)
    assert sent == expected
    assert all(0 < v <= 8192 and v % 28 == 0 for v in sent)
    assert 3136 <= sent[0] * sent[1] <= 1003520


@pytest.mark.parametrize("size", [(0, 1), (True, 56), (1.5, 56), (8193, 1),
                                  (4096, 4097), (8192, 1), (1, 8192)])
def test_holo_rejects_source_limits_and_unrepresentable_ratios_without_allocating(grounding, size):
    assert hasattr(grounding, "holo_image_size"), "Holo smart-resize contract is missing"
    with pytest.raises(grounding.GroundingError) as caught:
        grounding.holo_image_size(*size)
    assert caught.value.code == "grounding_invalid_response"


@pytest.mark.parametrize("family,size,sent", [
    ("holo1.5", (200, 100), (196, 112)), ("holo1.5", (201, 99), (196, 112)),
    ("holo1.5", (1, 1), (56, 56)), ("qwen3-vl", (201, 99), (201, 99)),
    ("holo2", (201, 99), (201, 99)), ("holo2", (1, 1), (1, 1)),
])
def test_client_prepares_whole_image_and_rounds_once(grounding, family, size, sent):
    from PIL.PngImagePlugin import PngInfo
    source = Image.new("RGB", size)
    for x in range(size[0]):
        for y in range(size[1]):
            source.putpixel((x, y), (x % 256, y % 256, (x + y) % 256))
    info = PngInfo()
    info.add_text("comment", "SYNTHETIC_IMAGE_METADATA")
    output = io.BytesIO()
    source.save(output, format="PNG", pnginfo=info)
    calls = []
    def transport(request, timeout):
        body = json.loads(request.data)
        encoded = body["messages"][0]["content"][0]["image_url"]["url"].split(",")[1]
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
            assert image.size == sent and image.info == {}
            expected = source.resize(sent, Image.Resampling.BICUBIC) if family == "holo1.5" else source
            assert image.tobytes() == expected.tobytes()  # No crop, pad, overlay or lost edge pixels.
        calls.append(timeout)
        coordinate = 0 if family == "holo2" else .49
        return completion(reply(coordinate, coordinate, family))
    configured = grounding.GroundingClient(grounding.GroundingConfig(
        endpoint_url="http://localhost:8080/v1/chat/completions", model="synthetic", model_family=family),
        transport=transport)
    point = configured.ground(image_png=output.getvalue(), target="corner",
                              original_width=size[0], original_height=size[1])
    assert (point.original_width, point.original_height) == size
    assert (point.image_width, point.image_height) == sent
    # .49 * 200 / 196 is .5; rounding in model space first would incorrectly yield 0.
    expected_x = 1 if family == "holo1.5" and size[0] in (200, 201) else 0
    assert (point.x, point.y) == (expected_x, 0)
    assert len(calls) == 1


def test_holo_preparation_uses_remaining_deadline_before_transport(grounding, monkeypatch):
    now = [0.0]
    resize = Image.Image.resize
    def slow_resize(*args, **kwargs):
        now[0] = 30
        return resize(*args, **kwargs)
    monkeypatch.setattr(Image.Image, "resize", slow_resize)
    configured = grounding.GroundingClient(grounding.GroundingConfig(
        endpoint_url="http://localhost/v1/chat/completions", model="synthetic", model_family="holo1.5"),
        transport=lambda *_: pytest.fail("expired preparation must not send"))
    with pytest.raises(grounding.GroundingError) as caught:
        configured.ground(image_png=png(200, 100), target="gear", original_width=200,
                          original_height=100, clock=lambda: now[0], deadline=30)
    assert caught.value.code == "grounding_timeout"


@pytest.mark.parametrize("failure", ["bytes", "dimension", "area", "ratio", "corrupt", "mismatch"])
def test_holo_preparation_fails_before_transport(grounding, monkeypatch, failure):
    import agent_kit.perception as perception
    data = png(200, 100)
    size = (200, 100)
    if failure == "bytes":
        monkeypatch.setattr(perception, "MAX_IMAGE_BYTES", len(data) - 1)
    elif failure in {"dimension", "area", "ratio"}:
        size = {"dimension": (8193, 1), "area": (4096, 4097), "ratio": (8192, 1)}[failure]
    elif failure == "corrupt":
        data = data[:33]
    else:
        size = (201, 100)
    configured = grounding.GroundingClient(grounding.GroundingConfig(
        endpoint_url="http://localhost/v1/chat/completions", model="synthetic", model_family="holo1.5"),
        transport=lambda *_: pytest.fail("invalid preparation must not send"))
    with pytest.raises(grounding.GroundingError) as caught:
        configured.ground(image_png=data, target="gear", original_width=size[0], original_height=size[1])
    assert caught.value.code == "grounding_invalid_response"


@pytest.mark.parametrize("outcome", ["ok", "malformed", "unavailable", "invalid_url"])
@pytest.mark.parametrize("family", ["qwen3-vl", "holo2"])
def test_client_diagnostics_never_include_raw_reply_image_or_invalid_url(grounding, capsys, caplog, outcome, family):
    import traceback
    caplog.set_level("DEBUG")
    raw = "SYNTHETIC_RAW_PRIVATE_REPLY"
    image = png()
    endpoint = "http://localhost/v1/chat/completions"
    if outcome == "invalid_url":
        endpoint = "http://synthetic:private@remote.invalid/" + raw
    config = grounding.GroundingConfig(endpoint_url=endpoint, model="benign-model", model_family=family)
    attempts = []
    def transport(*_):
        attempts.append(1)
        if outcome == "unavailable":
            raise OSError("private request: " + raw + base64.b64encode(image).decode())
        if outcome == "malformed":
            return raw.encode()
        if family == "holo2":
            return completion("<think>" + raw + "</think>" + reply(500, 500, family))
        return completion(json.dumps({"point_2d": [500, 500], "label": raw}))
    configured = grounding.GroundingClient(config, transport=transport)
    try:
        result = configured.ground(image_png=image, target="benign gear", original_width=40, original_height=20)
    except grounding.GroundingError as exc:
        assert outcome != "ok"
        diagnostics = repr(exc) + str(exc) + "".join(traceback.format_exception(exc))
    else:
        assert outcome == "ok"
        diagnostics = repr(result)
        assert not hasattr(result, "raw_reply")
    captured = capsys.readouterr()
    diagnostics += repr(config) + repr(configured) + caplog.text + captured.out + captured.err
    assert raw not in diagnostics and base64.b64encode(image).decode() not in diagnostics
    assert "synthetic:private" not in diagnostics
    assert len(attempts) == (0 if outcome == "invalid_url" else 1)
