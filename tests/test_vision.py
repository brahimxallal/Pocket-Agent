"""Perception policy with synthetic frames and an in-memory Asker only."""
from dataclasses import FrozenInstanceError, replace

import pytest
from PIL import Image

from agent_kit.jev_types import Answers, Box, Choice, JevError, Thresholds


class Asker:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def ask(self, image, questions, **kwargs):
        recorded = image.copy() if list(questions) == ["on"] else image
        self.calls.append((recorded, questions, kwargs))
        if list(questions) == ["on"] and (not self.answers or isinstance(self.answers[0], Answers)
                                          and "on" not in self.answers[0].nouls):
            return Answers(nouls={"on": .99}, latency_ms=5)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def answer(*, presence=.9, chosen="one", several=.05, confidence=.8,
           edges=(.3, .3, .5, .5)):
    return Answers(nouls={"present": presence},
                   choices={"count": Choice(chosen, {"none": .05, "several": several,
                                                     "one": .9}, .9)},
                   boxes={"where": Box(*edges, confidence)}, latency_ms=12)


def locate(asker, **kwargs):
    from agent_kit.vision import locate
    return locate(asker, Image.new("RGB", (2000, 1000)), "the button",
                  kwargs.pop("thresholds", Thresholds()), **kwargs)


def test_locate_questions_abstain_order_crop_and_frozen_result():
    a = Asker(answer())
    result = locate(a, region=(20, 30, 400, 500))
    assert result.accepted and result.code is None and result.point == (.4, .4)
    assert result.box == answer().boxes["where"]
    assert (result.presence, result.latency_ms, result.requests) == (.9, 17, 2)
    _, questions, options = a.calls[0]
    assert list(questions) == ["present", "count", "where"]
    assert questions["present"].kind == "noul"
    assert questions["present"].instructions == "the button is visible on the screen"
    assert questions["where"].kind == "box"
    assert questions["where"].instructions == "the button"
    assert questions["count"].kind == "choice"
    assert [key for key, _ in questions["count"].criteria] == ["none", "several", "one"]
    assert all(description for _, description in questions["count"].criteria)
    assert options == {"crop": (20, 30, 400, 500)}
    with pytest.raises(FrozenInstanceError):
        result.point = (0, 0)


@pytest.mark.parametrize("options,code", [
    ({"presence": .849, "several": .9, "confidence": .1,
      "edges": (0, 0, 1, 1)}, "target_not_found"),
    ({"chosen": "none", "several": .9, "confidence": .1}, "target_not_found"),
    ({"several": .5, "confidence": .1, "edges": (0, 0, 1, 1)}, "ambiguous_target"),
    ({"confidence": .549, "edges": (0, 0, 1, 1)}, "low_confidence"),
    ({"edges": (0, 0, 1, 1)}, "box_too_large"),
])
def test_gates_refuse_in_order_with_one_request(options, code):
    a = Asker(answer(**options))
    result = locate(a)
    assert not result.accepted and result.code == code
    assert result.point is None and result.requests == len(a.calls) == 1
    assert result.verification is None


def test_exact_presence_confidence_area_and_small_box_boundaries_accept():
    assert locate(Asker(answer(presence=.85, confidence=.55,
                               edges=(0, 0, .5, .5)))).accepted
    assert locate(Asker(answer(edges=(0, 0, .03, .5)))).requests == 2


def test_floor_raise_applies_to_coarse_and_refined_confidence():
    assert locate(Asker(answer(confidence=.64)), floor_raise=.1).code == "low_confidence"
    coarse = answer(edges=(.4, .4, .42, .5))
    refined = Answers(boxes={"where": Box(.4, .4, .42, .5, .64)}, latency_ms=7)
    result = locate(Asker(coarse, refined), floor_raise=.1)
    assert result.code == "refine_rejected" and result.requests == 2


@pytest.mark.parametrize("edges,expected", [
    ((0, 0, .01, .02), (0, 0, 280, 280)),
    ((.99, .98, 1, 1), (1720, 720, 280, 280)),
    ((.49, .49, .51, .51), (860, 360, 280, 280)),
    ((.1, .2, .9, .21), (216, 65, 1568, 280)),
])
def test_refinement_crop_edges_minimum_and_maximum(edges, expected):
    coarse = answer(edges=edges)
    refined = Answers(boxes={"where": coarse.boxes["where"]}, latency_ms=7)
    a = Asker(coarse, refined)
    result = locate(a)
    assert result.accepted and result.requests == len(a.calls) == 3
    assert result.latency_ms == 24 and result.point == coarse.boxes["where"].center
    assert list(a.calls[1][1]) == ["where"]
    assert a.calls[1][2] == {"crop": expected}
    assert a.calls[0][0] is a.calls[1][0]


def test_refinement_crop_cannot_exceed_a_small_frame():
    from agent_kit.vision import locate
    coarse = answer(edges=(0, 0, .01, .02))
    a = Asker(coarse, Answers(boxes=coarse.boxes))
    locate(a, Image.new("RGB", (100, 80)), "button", Thresholds())
    assert a.calls[1][2]["crop"] == (0, 0, 100, 80)


@pytest.mark.parametrize("refined,accepted", [
    (Box(.38, .4, .40, .5, .8), True),  # centre inside the expanded coarse box
    (Box(.36, .4, .38, .5, .8), False),
    (Box(.4, .1, .42, .2, .8), False),
    (Box(.4, .4, .42, .5, .54), False),
])
def test_refinement_confidence_and_centre_gate(refined, accepted):
    result = locate(Asker(answer(edges=(.4, .4, .42, .5)),
                          Answers(boxes={"where": refined})))
    assert result.accepted is accepted
    assert result.code == (None if accepted else "refine_rejected")
    assert result.point == (refined.center if accepted else None)


@pytest.mark.parametrize("value,decision", [(0, "fail"), (.15, "fail"),
                                           (.151, "uncertain"), (.849, "uncertain"),
                                           (.85, "pass"), (1, "pass")])
def test_see_thresholds_crop_question_and_frozen_result(value, decision):
    from agent_kit.vision import see
    a = Asker(Answers(nouls={"see": value}, latency_ms=6))
    result = see(a, Image.new("RGB", (100, 80)), "a dialog is open", Thresholds(),
                 region=(0, 0, 50, 80))
    assert (result.value, result.decision, result.latency_ms) == (value, decision, 6)
    assert len(a.calls) == 1
    assert a.calls[0][1]["see"].instructions == "a dialog is open"
    assert a.calls[0][1]["see"].kind == "noul"
    assert a.calls[0][2] == {"crop": (0, 0, 50, 80)}
    with pytest.raises(FrozenInstanceError):
        result.value = 0


def test_custom_see_thresholds():
    from agent_kit.vision import see
    result = see(Asker(Answers(nouls={"see": .7})), Image.new("RGB", (1, 1)),
                 "ready", replace(Thresholds(), see_pass=.7))
    assert result.decision == "pass"


@pytest.mark.parametrize("operation", ["locate", "see", "refine"])
def test_jev_error_propagates_unchanged(operation):
    from agent_kit.vision import see
    error = JevError("timeout")
    a = Asker(*([answer(edges=(.4, .4, .42, .5))] if operation == "refine" else []), error)
    with pytest.raises(JevError) as caught:
        if operation == "see":
            see(a, Image.new("RGB", (1, 1)), "ready", Thresholds())
        else:
            locate(a)
    assert caught.value is error


@pytest.mark.parametrize("point,origin,local", [
    ((0, 0), (0, 0), (0, 0)),
    ((1, 1), (440, 320), (359, 279)),
    ((.5, .5), (220, 160), (180, 140)),
    ((.1, .9), (0, 320), (80, 220)),
])
def test_verify_marked_crop_geometry_and_exact_question(point, origin, local):
    from agent_kit.vision import verify_point
    image = Image.new("RGB", (800, 600), "white")
    image.putpixel(origin, (0, 0, 255))
    before = image.tobytes()
    a = Asker(Answers(nouls={"on": .85}, latency_ms=13))
    result = verify_point(a, image, point, "the Save button", Thresholds())
    assert (result.value, result.passed, result.latency_ms) == (.85, True, 13)
    marked, questions, kwargs = a.calls[0]
    assert marked is not image and marked.size == (360, 280)
    assert kwargs == {} and list(questions) == ["on"]
    assert questions["on"].kind == "noul"
    assert questions["on"].instructions == (
        "The red crosshair is inside the clickable area of the Save button")
    cx, cy = local
    red = (255, 0, 0)
    assert marked.getpixel((cx, cy)) == red
    for dx, dy in [(9, 0), (-9, 0), (0, 9), (0, -9),
                   (16, 0), (-16, 0), (0, 16), (0, -16), (6, 6), (7, 6)]:
        if 0 <= cx + dx < 360 and 0 <= cy + dy < 280:
            assert marked.getpixel((cx + dx, cy + dy)) == red
    if local == (180, 140):
        assert marked.getpixel((cx + 17, cy)) == (255, 255, 255)
        assert marked.getpixel((cx + 4, cy + 4)) == (255, 255, 255)
        assert marked.getpixel((cx + 10, cy + 2)) == (255, 255, 255)
        assert marked.getpixel((0, 0)) == (0, 0, 255)
    assert image.tobytes() == before
    with pytest.raises(FrozenInstanceError):
        result.passed = False


@pytest.mark.parametrize("size", [(100, 80), (800, 80), (100, 600)])
def test_verify_crop_is_bounded_by_small_frames(size):
    from agent_kit.vision import verify_point
    a = Asker(Answers(nouls={"on": .9}))
    verify_point(a, Image.new("RGB", size), (.5, .5), "button", Thresholds())
    assert a.calls[0][0].size == (min(360, size[0]), min(280, size[1]))


@pytest.mark.parametrize("value,passed", [(.85, True), (.8499, False)])
def test_locate_verification_boundary_and_refusal(value, passed):
    a = Asker(answer(), Answers(nouls={"on": value}, latency_ms=8))
    result = locate(a)
    assert result.accepted is passed
    assert result.code == (None if passed else "unverified_target")
    assert result.point == ((.4, .4) if passed else None)
    assert result.verification == value
    assert result.requests == len(a.calls) == 2 and result.latency_ms == 20


def test_refined_point_is_the_verified_point():
    refined = Box(.4, .4, .42, .5, .8)
    a = Asker(answer(edges=(.4, .4, .42, .5)), Answers(boxes={"where": refined}),
              Answers(nouls={"on": .9}))
    result = locate(a)
    assert result.accepted and result.requests == 3 and result.verification == .9
    marked = a.calls[2][0]
    assert marked.getpixel((180, 140)) == (255, 0, 0)


def test_custom_verification_threshold_and_error_propagation():
    from agent_kit.vision import verify_point
    assert verify_point(Asker(Answers(nouls={"on": .7})), Image.new("RGB", (800, 600)),
                        (.5, .5), "button", replace(Thresholds(), verify=.7)).passed
    error = JevError("timeout")
    a = Asker(answer(), error)
    with pytest.raises(JevError) as caught:
        locate(a)
    assert caught.value is error


class SnapReader:
    def __init__(self, lines=None):
        from agent_kit.perception import Detection
        self.lines = lines if lines is not None else [Detection("Créer", (780, 380, 860, 420), .99)]
        self.calls = []

    def read(self, image, *, roi=None):
        assert roi is not None, "snap must never read the full frame"
        self.calls.append((image, roi))
        x, y, w, h = roi
        return [d for d in self.lines if x <= (d.bbox[0] + d.bbox[2]) / 2 < x + w
                and y <= (d.bbox[1] + d.bbox[3]) / 2 < y + h]


@pytest.mark.parametrize("value,accepted", [(.85, True), (.8499, False)])
def test_see_snap_is_accepted_only_after_second_point_verification(value, accepted):
    from agent_kit.vision import locate
    image, reader = Image.new("RGB", (2000, 1000)), SnapReader()
    a = Asker(answer(), Answers(nouls={"on": .1}, latency_ms=3),
              Answers(nouls={"on": value}, latency_ms=7))
    result = locate(a, image, "the 'Créer' button", Thresholds(), reader=reader)
    assert result.accepted is accepted and result.code == (None if accepted else "unverified_target")
    assert result.point == ((820.5 / 2000, 400.5 / 1000) if accepted else None)
    assert result.verification == value and result.requests == len(a.calls) == 3
    assert result.latency_ms == 22
    assert reader.calls == [(image, (200, 100, 1200, 600))]
    assert list(a.calls[-1][1]) == ["on"]


@pytest.mark.parametrize("describe,with_reader", [
    ("the 'Créer' button", False), ("the Créer button", True),
    ("the 'Créer' or 'Open' button", True), ("the '' button", True),
    ("the 'Créer' button's icon", True),
])
def test_see_snap_needs_reader_and_exactly_one_single_quoted_label(describe, with_reader):
    from agent_kit.vision import locate
    reader = SnapReader()
    a = Asker(answer(), Answers(nouls={"on": .1}))
    result = locate(a, Image.new("RGB", (2000, 1000)), describe, Thresholds(),
                    reader=reader if with_reader else None)
    assert result.code == "unverified_target" and result.requests == len(a.calls) == 2
    assert not reader.calls


@pytest.mark.parametrize("lines", [[], [
    ("Créer", (780, 380, 860, 420)), ("Créer", (780, 430, 860, 470))]])
def test_see_snap_missing_or_ambiguous_label_stays_unverified(lines):
    from agent_kit.perception import Detection
    from agent_kit.vision import locate
    reader = SnapReader([Detection(text, bbox, .99) for text, bbox in lines])
    a = Asker(answer(), Answers(nouls={"on": .1}))
    result = locate(a, Image.new("RGB", (2000, 1000)), "the 'Créer' button", Thresholds(), reader=reader)
    assert result.code == "unverified_target" and result.verification == .1
    assert result.requests == len(a.calls) == 2 and len(reader.calls) == 1


@pytest.mark.parametrize("edges,size,region,expected", [
    ((.5, .4, .6, .5), (1000, 600), None, (350, 150, 400, 240)),
    ((0, 0, .05, .05), (1000, 600), None, (0, 0, 400, 240)),
    ((.95, .95, 1, 1), (1000, 600), None, (600, 360, 400, 240)),
    ((.3, .3, .5, .5), (100, 80), None, (0, 0, 100, 80)),
    ((.5, .4, .6, .5), (1000, 600), (500, 0, 500, 600), (500, 150, 250, 240)),
    ((.5, .4, .6, .5), (1000, 600), (0, 0, 100, 100), None),
])
def test_text_crop_geometry_and_region_intersection(edges, size, region, expected):
    from agent_kit.vision import text_crop
    assert text_crop(Image.new("RGB", size), Box(*edges, .9), region=region) == expected


def test_see_snap_not_used_when_original_verification_passes_or_coarse_gate_fails():
    from agent_kit.vision import locate
    reader = SnapReader()
    for initial in [answer(), answer(presence=.1)]:
        a = Asker(initial)
        result = locate(a, Image.new("RGB", (2000, 1000)), "the 'Créer' button", Thresholds(), reader=reader)
        assert result.accepted is (initial.nouls["present"] >= .85)
    assert not reader.calls


def test_see_snap_uses_coarse_crop_after_small_box_refinement_and_counts_all_requests():
    from agent_kit.vision import locate
    reader = SnapReader()
    coarse = answer(edges=(.4, .4, .42, .5))
    a = Asker(coarse, Answers(boxes=coarse.boxes, latency_ms=2),
              Answers(nouls={"on": .1}, latency_ms=3), Answers(nouls={"on": .9}, latency_ms=4))
    result = locate(a, Image.new("RGB", (2000, 1000)), "the 'Créer' button", Thresholds(), reader=reader)
    assert result.accepted and result.requests == len(a.calls) == 4 and result.latency_ms == 21
    assert reader.calls[0][1] == (620, 300, 400, 300)


def test_see_snap_label_pipe_is_literal_and_region_limits_ocr():
    from agent_kit.perception import Detection
    from agent_kit.vision import locate
    reader = SnapReader([Detection("A|B", (780, 380, 860, 420), .99)])
    a = Asker(answer(), Answers(nouls={"on": .1}), Answers(nouls={"on": .9}))
    result = locate(a, Image.new("RGB", (2000, 1000)), "the 'A|B' button", Thresholds(),
                    reader=reader, region=(800, 0, 1200, 1000))
    assert result.accepted and reader.calls[0][1] == (800, 100, 600, 600)
