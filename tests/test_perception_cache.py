"""Exact-frame OCR computation reuse with synthetic pixels and a fake CPU engine."""
import dataclasses
import io
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from PIL import Image

from agent_kit.kvm_client import Screenshot
from agent_kit.perception import PerceptionEngine, PerceptionError, RapidOCRDetector


def shot(color="white", **updates):
    data = io.BytesIO()
    Image.new("RGB", (100, 60), color).save(data, "PNG")
    source = Screenshot(data.getvalue(), "image/png", 100, 60, 400, 300, 0,
                        observation_id="first", control_epoch="epoch-a",
                        source_generation="source-a", crop_x=20, crop_y=30,
                        crop_w=200, crop_h=120)
    return dataclasses.replace(source, **updates)


def cpu_detector(callback=None, detector_type=RapidOCRDetector):
    # Exercise the real CPU adapter without loading models, using its normal output shape.
    detector = object.__new__(detector_type)
    detector._lock = threading.Lock()
    calls = []

    def infer(image):
        calls.append(image.getpixel((0, 0)))
        label = callback(image) if callback else "Save"
        return SimpleNamespace(boxes=[[[10, 10], [50, 10], [50, 30], [10, 30]]],
                               txts=(label,), scores=(.9,))

    detector._engine = infer
    return detector, calls


def test_identical_fresh_frames_reuse_only_ocr_and_create_fresh_bound_marks():
    detector, calls = cpu_detector()
    engine = PerceptionEngine(detector=detector)
    first = engine.analyze(shot())
    second = engine.analyze(shot(observation_id="second"))
    assert len(calls) == 1
    assert first.data == second.data and first.source_sha256 == second.source_sha256
    assert first.marks == second.marks and first.marks[0] is not second.marks[0]
    assert first.observation_id == "first" and second.observation_id == "second"


@pytest.mark.parametrize("change", [
    {"color": "black"}, {"control_epoch": "epoch-b"}, {"source_generation": "source-b"},
    {"screen_w": 500}, {"screen_h": 400}, {"crop_x": 21}, {"crop_y": 31},
    {"crop_w": 201}, {"crop_h": 121},
])
def test_changed_source_geometry_or_control_never_uses_cached_detections(change):
    detector, calls = cpu_detector()
    engine = PerceptionEngine(detector=detector)
    engine.analyze(shot())
    second = engine.analyze(shot(observation_id="second", **change))
    assert len(calls) == 2 and second.observation_id == "second"


@pytest.mark.parametrize("change", [
    {"mime": "image/jpeg"}, {"mime": "not-an-image"}, {"image_w": 99},
    {"crop_x": -1}, {"observation_id": ""}, {"control_epoch": ""}, {"data": b"invalid"},
])
def test_cache_warmth_does_not_bypass_source_validation(change):
    detector, calls = cpu_detector()
    engine = PerceptionEngine(detector=detector)
    engine.analyze(shot())
    with pytest.raises(PerceptionError):
        engine.analyze(shot(**change))
    assert len(calls) == 1


def test_single_entry_and_setting_or_detector_changes_force_inference():
    detector, calls = cpu_detector()
    engine = PerceptionEngine(detector=detector)
    for frame in (shot(), shot("black"), shot()):
        engine.analyze(frame)
    assert len(calls) == 3
    engine.max_marks = 1
    engine.analyze(shot())
    assert len(calls) == 4
    engine.min_confidence = .95
    assert engine.analyze(shot()).marks == ()
    assert len(calls) == 5
    replacement, replacement_calls = cpu_detector()
    engine.detector = replacement
    engine.analyze(shot())
    assert len(replacement_calls) == 1


def test_custom_callables_and_cpu_subclasses_are_not_cached():
    from agent_kit.perception import Detection
    seen = []

    def stateful(image):
        seen.append(True)
        return [Detection(str(len(seen)), (10, 10, 50, 30), .9)]

    engine = PerceptionEngine(detector=stateful)
    assert engine.analyze(shot()).marks[0].text == "1"
    assert engine.analyze(shot()).marks[0].text == "2"

    class CustomCPU(RapidOCRDetector):
        pass

    detector, calls = cpu_detector(detector_type=CustomCPU)
    engine = PerceptionEngine(detector=detector)
    engine.analyze(shot())
    engine.analyze(shot())
    assert len(calls) == 2


def test_failed_inference_is_not_cached():
    attempts = []

    def fail_once(image):
        attempts.append(True)
        if len(attempts) == 1:
            raise ValueError("synthetic failure")
        return "Save"

    detector, calls = cpu_detector(fail_once)
    engine = PerceptionEngine(detector=detector)
    with pytest.raises(PerceptionError):
        engine.analyze(shot())
    assert engine.analyze(shot(observation_id="second")).marks[0].text == "Save"
    engine.analyze(shot(observation_id="third"))
    assert len(calls) == 2


def test_cached_detections_preserve_filtering_limits_and_exclude_visual_guesses():
    from agent_kit.perception import append_visual_point
    detector, calls = cpu_detector()
    original = detector._engine

    def mixed(image):
        original(image)
        box = [[10, 10], [50, 10], [50, 30], [10, 30]]
        return SimpleNamespace(boxes=[box] * 5, txts=("Save", "Save", "", "Low", "Next"),
                               scores=(.9, .9, .9, .1, .9))

    detector._engine = mixed
    engine = PerceptionEngine(detector=detector, max_marks=1)
    first = engine.analyze(shot())
    visual = append_visual_point(first, point=(80, 40), query="Synthetic icon", model="fake",
                                 model_family="holo2", endpoint="127.0.0.1:8080")
    second = engine.analyze(shot(observation_id="second"))
    assert len(calls) == 1 and len(visual.marks) == 2
    assert len(second.marks) == 1 and second.marks[0].kind == "ocr_text"
    assert first.marks == second.marks and first.data == second.data
    assert first.discarded_count == second.discarded_count == 3
    assert first.truncated is second.truncated is True


def test_concurrent_misses_keep_detections_and_bindings_separate():
    entered, release = threading.Event(), threading.Event()

    def label(image):
        white = image.getpixel((0, 0)) == (255, 255, 255)
        if white:
            entered.set()
            assert release.wait(3)
        return "White" if white else "Black"

    detector, calls = cpu_detector(label)
    engine = PerceptionEngine(detector=detector)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(engine.analyze, shot())
        assert entered.wait(3)
        second = pool.submit(engine.analyze, shot("black", observation_id="second"))
        release.set()
        a, b = first.result(timeout=3), second.result(timeout=3)
    assert a.marks[0].text == "White" and a.observation_id == "first"
    assert b.marks[0].text == "Black" and b.observation_id == "second"
    assert a.source_sha256 != b.source_sha256 and len(calls) == 2
