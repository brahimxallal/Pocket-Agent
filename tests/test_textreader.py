"""Synthetic-only tests for the script reader; no capture or input devices."""

import importlib
import sys
import types
import gc
import threading
import weakref
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image
import numpy as np

from agent_kit.perception import Detection, PerceptionError


def reader_module():
    return importlib.import_module("agent_kit.textreader")


class RecordingDetector:
    def __init__(self, detections=()):
        self.detections = detections
        self.calls = []

    def __call__(self, image):
        self.calls.append(image.copy())
        return self.detections


def test_full_read_is_lazy_rgb_and_in_reading_order():
    module = reader_module()
    detector = RecordingDetector([
        Detection("second", (100, 80, 160, 100), 0.8),
        Detection("first", (20, 10, 80, 30), 0.9),
    ])
    creations = []

    def factory():
        creations.append(True)
        return detector

    reader = module.TextReader(factory)
    assert not creations
    image = Image.new("RGB", (320, 160), "white")
    result = reader.read(image)
    assert isinstance(result, tuple)
    assert [d.text for d in result] == ["first", "second"]
    assert result[0].bbox == (20, 10, 80, 30)
    assert len(creations) == 1
    assert detector.calls[0].size == image.size
    assert detector.calls[0].mode == "RGB"
    assert image.getpixel((0, 0)) == (255, 255, 255)



def test_single_line_is_opt_in_and_keeps_region_cache():
    module = reader_module()
    region = Detection("region", (2, 3, 70, 19), .90)
    line = Detection("line", (0, 0, 100, 24), .95)

    class Detector(RecordingDetector):
        def read_line(self, image):
            assert image.mode == "RGB" and image.size == (100, 24)
            return (line,)

    detector = Detector([region])
    creations = []

    def make_detector():
        creations.append(True)
        return detector

    reader = module.TextReader(make_detector)
    with Image.new("L", (100, 24)) as invalid:
        with pytest.raises(PerceptionError, match="bounded decoded RGB"):
            reader.read_line(invalid)
    assert not creations
    with Image.new("RGB", (100, 24), "white") as crop:
        assert reader.read(crop) == (region,)
        assert reader.read_line(crop) == (line,)
        assert reader.read(crop) == (region,)
    assert len(creations) == len(detector.calls) == 1



def test_single_line_reports_unavailable_for_region_only_detector():
    module = reader_module()
    detector = RecordingDetector()
    reader = module.TextReader(lambda: detector)
    with Image.new("RGB", (100, 24), "white") as crop:
        with pytest.raises(PerceptionError, match="does not support single-line OCR") as error:
            reader.read_line(crop)
    assert error.value.code == "perception_unavailable"
    assert not detector.calls


def test_roi_pixels_are_not_resized_and_boxes_are_in_full_image():
    detector = RecordingDetector([Detection("Save", (10, 5, 80, 25), 0.97)])
    reader = reader_module().TextReader(lambda: detector)
    image = Image.new("RGB", (800, 600), "white")
    image.putpixel((207, 103), (1, 2, 3))
    result = reader.read(image, roi=(200, 100, 300, 120), binding=("epoch", 1))
    assert detector.calls[0].size == (300, 120)
    assert detector.calls[0].getpixel((7, 3)) == (1, 2, 3)
    assert result == (Detection("Save", (210, 105, 280, 125), 0.97),)


@pytest.mark.parametrize("roi", [(-1, 0, 10, 10), (0, 0, 0, 10),
                                     (0, 0, 101, 10), (0.5, 0, 10, 10),
                                     (True, 0, 10, 10), (0, 0, 10)])
def test_invalid_roi_fails_before_inference(roi):
    detector = RecordingDetector()
    reader = reader_module().TextReader(lambda: detector)
    with pytest.raises((ValueError, PerceptionError)):
        reader.read(Image.new("RGB", (100, 100)), roi=roi)
    assert not detector.calls


@pytest.mark.parametrize("max_lines", [0, -1, True, 1.2, 1001])
def test_invalid_line_budget(max_lines):
    with pytest.raises(ValueError):
        reader_module().TextReader(max_lines=max_lines)


def test_line_budget_filters_empty_and_duplicate_detections():
    line = Detection("one", (5, 5, 30, 15), 0.9)
    detector = RecordingDetector([Detection(" ", (1, 1, 2, 2), 0.9), line, line,
                                  Detection("two", (5, 30, 30, 40), 0.9)])
    reader = reader_module().TextReader(lambda: detector, max_lines=1)
    assert reader.read(Image.new("RGB", (100, 100))) == (line,)


def test_bad_detector_output_is_not_cached():
    detector = RecordingDetector([Detection("bad", (-1, 0, 10, 20), 0.9)])
    reader = reader_module().TextReader(lambda: detector)
    image = Image.new("RGB", (100, 100))
    with pytest.raises(PerceptionError):
        reader.read(image)
    detector.detections = [Detection("good", (0, 0, 10, 20), 0.9)]
    assert reader.read(image)[0].text == "good"
    assert len(detector.calls) == 2


def fake_backend(tmp_path, monkeypatch):
    package = tmp_path / "rapidocr"
    models = package / "models"
    models.mkdir(parents=True)
    for role in ("det", "cls", "rec"):
        (models / ("fake_" + role + "_small.onnx")).write_bytes(b"synthetic")
    engines = []

    class FakeRapidOCR:
        def __init__(self, params):
            self.params = params
            self.cfg = types.SimpleNamespace(
                Global=types.SimpleNamespace(), Det=types.SimpleNamespace())
            self.calls = []
            engines.append(self)

        def __call__(self, image):
            self.calls.append(image.copy())
            return types.SimpleNamespace(boxes=[[[5, 5], [50, 5], [50, 25], [5, 25]]],
                                         txts=("Save",), scores=(0.98,))

    monkeypatch.setitem(sys.modules, "rapidocr", types.SimpleNamespace(
        __file__=str(package / "__init__.py"), RapidOCR=FakeRapidOCR))
    return engines


def test_default_backend_is_local_cpu_classifier_off_and_padded_not_upscaled(tmp_path, monkeypatch):
    engines = fake_backend(tmp_path, monkeypatch)
    reader = reader_module().TextReader()
    assert not engines
    result = reader.read(Image.new("RGB", (600, 120), "white"))
    assert result == (Detection("Save", (5, 5, 50, 25), 0.98),)
    assert len(engines) == 1
    engine = engines[0]
    assert engine.use_cls is False
    assert engine.cfg.Global.use_preprocess_img is False
    assert engine.cfg.Global.use_vertical_padding is False
    assert engine.cfg.Det.limit_type == "max"
    assert engine.cfg.Det.limit_side_len == 1920
    assert engine.calls[0].size == (608, 128)
    assert engine.calls[0].getpixel((599, 119)) == (255, 255, 255)
    assert all(engine.params[role + ".model_path"] for role in ("Det", "Cls", "Rec"))
    for provider in ("cuda", "dml", "cann", "coreml"):
        assert engine.params["EngineConfig.onnxruntime.use_" + provider] is False


def test_missing_models_refuses_without_constructing_backend(tmp_path, monkeypatch):
    def forbidden(**kwargs):
        pytest.fail("must not initialize or download without local models")

    monkeypatch.setitem(sys.modules, "rapidocr", types.SimpleNamespace(
        __file__=str(tmp_path / "__init__.py"), RapidOCR=forbidden))
    with pytest.raises(PerceptionError, match="local.*models"):
        reader_module().TextReader().read(Image.new("RGB", (100, 100)))


def panel(lines, size=(768, 384)):
    """Solid synthetic text lines; background pixels encode crop origins."""
    from PIL import ImageDraw

    yy, xx = np.indices((size[1], size[0]))
    pixels = np.empty((size[1], size[0], 3), dtype=np.uint8)
    pixels[:, :, 0], pixels[:, :, 1], pixels[:, :, 2] = xx % 256, yy % 256, 255
    image = Image.fromarray(pixels)
    draw = ImageDraw.Draw(image)
    for label, box in lines:
        x0, y0, x1, y1 = box
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), fill=(label, 0, 0))
    return image


class PixelDetector:
    """Recognizes labeled rectangular lines and records only inferred crop geometry."""

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, image):
        pixels = np.asarray(image)
        with self.lock:
            self.calls.append((image.getpixel((0, 0)), image.size))
        result = []
        mask = pixels[:, :, 2] == 0
        for label in np.unique(pixels[:, :, 0][mask]):
            yy, xx = np.where(mask & (pixels[:, :, 0] == label))
            result.append(Detection(str(label), (int(xx.min()), int(yy.min()),
                                                int(xx.max()) + 1, int(yy.max()) + 1), 1.0))
        return result


def new_reader(detector=None, **kwargs):
    detector = detector or PixelDetector()
    return reader_module().TextReader(lambda: detector, **kwargs), detector


def test_identical_pixels_do_zero_inference_even_in_a_new_pil_object():
    reader, detector = new_reader()
    image = panel([(1, (20, 20, 140, 40))])
    expected = reader.read(image, binding="epoch")
    detector.calls.clear()
    assert reader.read(image.copy(), binding="epoch") == expected
    assert not detector.calls


def test_local_change_reads_only_padded_area_and_reuses_outside_lines():
    reader, detector = new_reader()
    outside = (9, (570, 240, 720, 265))
    first = panel([(1, (90, 60, 170, 85)), outside])
    changed = panel([(2, (90, 60, 170, 85)), outside])
    old = reader.read(first)
    detector.calls.clear()
    result = reader.read(changed)
    cold, _ = new_reader()
    assert result == cold.read(changed)
    assert next(d for d in result if d.text == "9") is next(d for d in old if d.text == "9")
    assert len(detector.calls) == 1
    origin, size = detector.calls[0]
    assert size[0] < changed.width // 2 and size[1] < changed.height // 2
    assert origin[0] < 90 and origin[1] < 60
    assert origin[0] + size[0] > 170 and origin[1] + size[1] > 85


def test_line_straddling_changed_tile_is_reread_whole_without_duplicates():
    reader, detector = new_reader()
    image = panel([(3, (30, 60, 460, 85)), (4, (580, 250, 700, 275))])
    reader.read(image)
    changed = image.copy()
    # Only one end changes, but the resulting line box still spans many tiles.
    from PIL import ImageDraw
    ImageDraw.Draw(changed).rectangle((455, 60, 470, 84), fill=(3, 0, 0))
    detector.calls.clear()
    result = reader.read(changed)
    cold, _ = new_reader()
    assert result == cold.read(changed)
    assert [d.text for d in result] == ["3", "4"]
    assert result[0].bbox == (30, 60, 471, 85)
    assert max(size[0] for _, size in detector.calls) >= 441


def test_new_line_reaching_crop_edge_expands_and_does_not_drop_neighbors():
    reader, _ = new_reader()
    lines = [(1, (100, 70, 150, 90)), (8, (290, 70, 400, 90)),
             (9, (600, 250, 700, 275))]
    image = panel(lines)
    reader.read(image)
    # Bridge the old first and second lines with a newly merged line.
    changed = panel([(2, (100, 70, 420, 90)), lines[2]])
    cold, _ = new_reader()
    assert reader.read(changed) == cold.read(changed)


def test_separate_changes_do_not_ocr_large_unchanged_gap():
    reader, detector = new_reader()
    image = panel([(1, (25, 25, 60, 45)), (2, (650, 300, 700, 320))])
    reader.read(image)
    changed = panel([(3, (25, 25, 60, 45)), (4, (650, 300, 700, 320))])
    detector.calls.clear()
    cold, _ = new_reader()
    assert reader.read(changed) == cold.read(changed)
    assert len(detector.calls) == 2
    assert sum(w * h for _, (w, h) in detector.calls) < image.width * image.height // 3


class EdgeContextDetector(PixelDetector):
    """A cropped line needs context; unrelated crops retain the same result."""

    def __init__(self, *, merge=False):
        super().__init__()
        self.merge = merge
        self.fail_expanded = False

    def __call__(self, image):
        result = super().__call__(image)
        if self.fail_expanded and image.height >= 170 and any(d.text == "4" for d in result):
            raise PerceptionError("expanded crop failed")
        if (image.width < 600 if self.merge else image.height < 170):
            result = [Detection(d.text,
                                (0 if self.merge else d.bbox[0], 0,
                                 d.bbox[2], d.bbox[3]), d.confidence)
                      if d.text == "4" else d for d in result]
        return result


@pytest.mark.parametrize("merge", [False, True])
def test_edge_growth_reads_each_distinct_crop_only_once(merge):
    detector = EdgeContextDetector(merge=merge)
    reader, _ = new_reader(detector)
    first = panel([(1, (25, 25, 60, 45)), (2, (650, 300, 700, 320))])
    changed = panel([(3, (25, 25, 60, 45)), (4, (650, 300, 700, 320))])
    reader.read(first, binding="same")
    detector.calls.clear()
    actual = reader.read(changed, binding="same")
    cold, _ = new_reader(EdgeContextDetector(merge=merge))
    assert actual == cold.read(changed)
    assert len(detector.calls) >= 3  # Exercise real edge growth, not just two crops.
    assert len(detector.calls) == len(set(detector.calls))
    if merge:
        assert any(width >= 700 for _, (width, _) in detector.calls)
    # A later image may change a previously reusable crop at the same coordinates.
    later = panel([(5, (25, 25, 60, 45)), (4, (650, 300, 700, 320))])
    detector.calls.clear()
    assert reader.read(later, binding="same") == cold.read(later, binding="new")
    assert detector.calls


def test_reused_crop_results_do_not_survive_a_failed_read():
    detector = EdgeContextDetector()
    reader, _ = new_reader(detector)
    first = panel([(1, (25, 25, 60, 45)), (2, (650, 300, 700, 320))])
    changed = panel([(3, (25, 25, 60, 45)), (4, (650, 300, 700, 320))])
    before = reader.read(first)
    detector.calls.clear()
    detector.fail_expanded = True
    with pytest.raises(PerceptionError, match="expanded crop failed"):
        reader.read(changed)
    stable_crop = detector.calls[0]
    detector.calls.clear()
    assert reader.read(first) == before
    assert not detector.calls
    detector.fail_expanded = False
    cold, _ = new_reader()
    assert reader.read(changed) == cold.read(changed)
    assert detector.calls.count(stable_crop) == 1


@pytest.mark.parametrize("change", ["binding", "size", "roi"])
def test_geometry_and_binding_changes_drop_the_cache(change):
    reader, detector = new_reader()
    image = panel([(1, (20, 20, 80, 40))])
    reader.read(image, binding="a")
    detector.calls.clear()
    kwargs = {"binding": "b" if change == "binding" else "a"}
    if change == "size":
        image = panel([(1, (20, 20, 80, 40))], size=(800, 400))
    if change == "roi":
        kwargs["roi"] = (0, 0, 200, 100)
    reader.read(image, **kwargs)
    assert len(detector.calls) == 1
    assert detector.calls[0][1] == ((200, 100) if change == "roi" else image.size)


def test_roi_incremental_ignores_changes_elsewhere_and_offsets_new_boxes():
    reader, detector = new_reader()
    roi = (200, 100, 400, 160)
    image = panel([(1, (230, 125, 300, 145)), (9, (20, 20, 80, 40))])
    expected = reader.read(image, roi=roi)
    changed_outside = panel([(1, (230, 125, 300, 145)), (8, (20, 20, 80, 40))])
    detector.calls.clear()
    assert reader.read(changed_outside, roi=roi) == expected
    assert not detector.calls
    changed_inside = panel([(2, (230, 125, 300, 145))])
    cold, _ = new_reader()
    assert reader.read(changed_inside, roi=roi) == cold.read(changed_inside, roi=roi)


def test_color_only_changes_with_equal_grayscale_are_not_missed():
    # PIL maps both colors to luminance 76. A grayscale-only equality key is unsafe.
    colors = [(255, 0, 0), (0, 130, 0)]
    images = [Image.new("RGB", (100, 100), color) for color in colors]
    assert images[0].convert("L").tobytes() == images[1].convert("L").tobytes()
    reader, detector = new_reader(RecordingDetector())
    reader.read(images[0])
    reader.read(images[1])
    assert len(detector.calls) == 2


def test_cache_is_one_small_tile_map_and_detection_set_without_retained_images():
    reader, _ = new_reader()
    references = []
    for label in range(1, 30):
        image = panel([(label, (30, 30, 70, 50))])
        references.append(weakref.ref(image))
        reader.read(image, binding=label)
    del image
    gc.collect()
    assert all(ref() is None for ref in references)
    # Cache state is deliberately inspectable: no frame history or RGB image.
    assert len(reader._tiles) <= 12 * 6
    assert len(reader._detections) == 1
    assert not any(isinstance(value, Image.Image) for value in vars(reader).values())


def test_max_lines_does_not_promote_stale_truncated_results():
    reader, _ = new_reader(max_lines=1)
    image = panel([(1, (20, 20, 80, 40)), (2, (20, 240, 80, 260))])
    reader.read(image)
    changed = panel([(2, (20, 240, 80, 260))])
    cold, _ = new_reader(max_lines=1)
    assert reader.read(changed) == cold.read(changed)


def test_concurrent_reads_are_serialized_without_cross_frame_cache_mixups():
    reader, _ = new_reader()
    images = [panel([(label, (20, 20, 80, 40))]) for label in range(1, 13)]

    def read(index):
        result = reader.read(images[index], binding=index % 3)
        return [d.text for d in result]

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(read, range(len(images))))
    assert results == [[str(label)] for label in range(1, 13)]


def test_failed_incremental_read_leaves_previous_cache_consistent():
    detector = RecordingDetector([Detection("before", (10, 10, 30, 30), 0.9)])
    reader, _ = new_reader(detector)
    image = Image.new("RGB", (300, 300), "white")
    original = reader.read(image)
    changed = image.copy()
    changed.putpixel((20, 20), (0, 0, 0))
    detector.detections = [Detection("invalid", (-1, 0, 30, 30), 0.9)]
    with pytest.raises(PerceptionError):
        reader.read(changed)
    detector.calls.clear()
    assert reader.read(image) == original
    assert not detector.calls


def test_incremental_matches_cold_across_generated_edit_sequence():
    import random

    randomizer = random.Random(736)
    reader, _ = new_reader()
    cold, _ = new_reader()
    boxes = [(25, 30, 225, 50), (320, 30, 500, 50), (70, 140, 400, 170),
             (500, 250, 710, 280)]
    labels = [1, 2, 3, 4]
    for step in range(20):
        index = randomizer.randrange(len(boxes))
        labels[index] = 10 + step
        image = panel(list(zip(labels, boxes)))
        assert reader.read(image, binding="same") == cold.read(image, binding=step)


def generated_text_panel(changed=False):
    from PIL import ImageDraw, ImageFont

    image = Image.new("RGB", (960, 480), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=24)
    for x, y, text in [(40, 40, "File Edit View"),
                       (40, 150, "Status READY" if changed else "Status WAIT"),
                       (600, 330, "Keep this line")]:
        draw.text((x, y), text, font=font, fill="black")
    return image


def test_installed_rapidocr_incremental_matches_cold_on_generated_images(monkeypatch):
    if importlib.util.find_spec("rapidocr") is None:
        pytest.skip("optional local RapidOCR environment is not installed")
    import socket

    def no_network(*args, **kwargs):
        pytest.fail("local OCR must not connect to a network")

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    module = reader_module()
    backend = module._FastDetector()
    incremental = module.TextReader(lambda: backend)
    cold = module.TextReader(lambda: backend)
    before = incremental.read(generated_text_panel())
    image = generated_text_panel(changed=True)
    actual = incremental.read(image)
    expected = cold.read(image)
    assert len(actual) == len(expected) >= 3
    assert [d.text for d in actual] == [d.text for d in expected]
    assert any("READY" in d.text for d in actual)
    for a, b in zip(actual, expected):
        assert a.bbox == pytest.approx(b.bbox, abs=2)
    assert next(d for d in actual if "Keep" in d.text) is next(d for d in before if "Keep" in d.text)


def find(detections, pattern, **kwargs):
    return reader_module().find_text(detections, pattern, **kwargs)


def line(text, box=(0, 0, 140, 20)):
    return Detection(text, box, 0.9)


def test_find_returns_word_subbox_and_center_in_a_merged_menu_line():
    match = find([line("File Edit View")], "Edit")
    assert match.text == "Edit"
    assert match.bbox == pytest.approx((50, 0, 90, 20))
    assert match.point == (70, 10)
    assert match.matches == 1
    assert match.priority == "words"


@pytest.mark.parametrize("pattern,text,priority", [
    ("EDIT", "Edit", "exact"),
    ("  ouvrir   fichier ", "Ouvrir\t Fichier", "exact"),
    ("ÉDITER", "Éditer", "exact"),
    ("e\u0301diter", "ÉDITER", "exact"),
    ("STRASSE", "Straße", "exact"),
    ("File Edit", "File Edit View", "words"),
    ("port", "Transport", "substring"),
    ("Settings", "Settlngs", "fuzzy"),
    ("Save settings", "Save settlngs now", "fuzzy"),
])
def test_find_normalization_and_priorities(pattern, text, priority):
    match = find([line(text)], pattern)
    assert match is not None
    assert match.priority == priority


def test_find_global_priority_precedes_reading_order_and_alternative_order():
    detections = [line("Save As", (0, 0, 140, 20)),
                  line("Save", (0, 40, 140, 60)),
                  line("NotSave", (0, 80, 140, 100))]
    match = find(detections, "missing|Save")
    assert match.bbox == (0, 40, 140, 60)
    assert match.priority == "exact"
    assert match.matches == 1


def test_find_whole_words_precede_substring_and_fuzzy():
    detections = [line("transporter", (0, 0, 140, 20)),
                  line("Open port now", (0, 40, 140, 60)),
                  line("p0rt", (0, 80, 140, 100))]
    match = find(detections, "port")
    assert match.priority == "words"
    assert match.bbox[1] == 40


def test_find_alternatives_literal_pipe_and_duplicate_alternatives():
    detections = [line("A|B", (0, 0, 140, 20)), line("Other", (0, 40, 140, 60))]
    assert find(detections, r"missing|A\|B").text == "A|B"
    assert find(detections, r"A\|B|A\|B").matches == 1
    assert find(detections, "missing|Other").text == "Other"


def test_find_nth_counts_all_winning_spans_by_reading_order():
    detections = [line("Save", (100, 100, 140, 120)),
                  line("Save", (100, 10, 140, 30)),
                  line("Save", (10, 10, 50, 30)),
                  line("Save As", (0, 0, 140, 20))]
    for nth, box in enumerate([(10, 10, 50, 30), (100, 10, 140, 30), (100, 100, 140, 120)], 1):
        match = find(detections, "Save", nth=nth)
        assert match.matches == 3
        assert match.bbox == box
    assert find(detections, "Save", nth=4) is None


def test_find_multiple_spans_in_one_line_are_ambiguous_and_have_distinct_boxes():
    detection = line("Go Go", (10, 20, 110, 40))
    first = find([detection], "Go")
    second = find([detection], "Go", nth=2)
    assert first.matches == second.matches == 2
    assert first.bbox == (10, 20, 50, 40)
    assert second.bbox == (70, 20, 110, 40)


def test_find_region_filters_matched_span_not_merged_line_center():
    detection = line("File Edit View", (0, 20, 140, 40))
    assert find([detection], "File", region=(0, 0, 45, 60)) is not None
    assert find([detection], "File", region=(50, 0, 90, 60)) is None
    assert find([detection], "View|File", region=(95, 0, 45, 60)).text == "View"


def test_find_whitespace_and_case_expansion_use_original_character_positions():
    match = find([line("File   Edit View", (0, 0, 160, 20))], "EDIT")
    assert match.bbox == (70, 0, 110, 20)
    match = find([line("Straße Menü", (0, 0, 110, 20))], "STRASSE")
    assert match.text == "Straße"
    assert match.bbox == (0, 0, 60, 20)


def test_find_no_match_or_low_fuzzy_similarity_returns_none():
    assert find([line("abc")], "xyz") is None
    assert find([], "Save") is None
    assert find([line("Setings")], "Settings").priority == "fuzzy"
    assert find([line("Stigs")], "Settings") is None


@pytest.mark.parametrize("nth", [0, -1, True, 1.5])
def test_find_rejects_invalid_nth(nth):
    with pytest.raises(ValueError):
        find([], "Save", nth=nth)


@pytest.mark.parametrize("pattern", ["", "   ", "|", "Save|", None, 1])
def test_find_rejects_empty_patterns_and_alternatives(pattern):
    with pytest.raises(ValueError):
        find([], pattern)


@pytest.mark.parametrize("value,expected", [(None, -1), ("1", 1), ("4", 4), ("8", 8)])
def test_ocr_threads_configured_before_lazy_model_creation(monkeypatch, value, expected):
    module = reader_module()
    if value is None:
        monkeypatch.delenv("POCKET_OCR_THREADS", raising=False)
    else:
        monkeypatch.setenv("POCKET_OCR_THREADS", value)
    cfg = types.SimpleNamespace(
        Global=types.SimpleNamespace(), Det=types.SimpleNamespace(),
        EngineConfig=types.SimpleNamespace(
            onnxruntime=types.SimpleNamespace(intra_op_num_threads=-1)))

    def initialize(self):
        self._engine = types.SimpleNamespace(cfg=cfg)

    monkeypatch.setattr(module.RapidOCRDetector, "__init__", initialize)
    backend = module._FastDetector()
    assert backend._engine.cfg.EngineConfig.onnxruntime.intra_op_num_threads == expected


@pytest.mark.parametrize("value", ["", "0", "9", "-1", "1.5", "many", " 2", "+2", "02"])
def test_ocr_threads_reject_invalid_values_before_loading_models(monkeypatch, value):
    module = reader_module()
    monkeypatch.setenv("POCKET_OCR_THREADS", value)
    loaded = []
    def initialize(self):
        loaded.append(True)
        self._engine = types.SimpleNamespace(cfg=types.SimpleNamespace(
            Global=types.SimpleNamespace(), Det=types.SimpleNamespace()))
    monkeypatch.setattr(module.RapidOCRDetector, "__init__", initialize)
    with pytest.raises(ValueError, match="POCKET_OCR_THREADS"):
        module._FastDetector()
    assert not loaded


def test_default_detector_preserves_whole_lines_at_full_image_coordinates(monkeypatch):
    if importlib.util.find_spec("rapidocr") is None:
        pytest.skip("optional local RapidOCR environment is not installed")
    from PIL import ImageDraw, ImageFont
    import socket
    def no_network(*args, **kwargs):
        pytest.fail("local OCR must not connect to a network")
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, no_network)
    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket, "getaddrinfo", no_network)
    with Image.new("RGB", (1920, 1080), "#16181b") as image:
        draw = ImageDraw.Draw(image)
        font = ImageFont.load_default(size=16)
        expected = [f"Row {index + 1:03d} Memory Ready" for index in range(40)]
        for index, text in enumerate(expected):
            draw.text((24, 24 + index * 25), text, font=font, fill="#eeeeee")
        reader = reader_module().TextReader()
        detections = reader.read(image)
        assert {d.text for d in detections} == set(expected)
        for index, text in enumerate(expected):
            box = next(d.bbox for d in detections if d.text == text)
            assert 10 < box[0] < 40
            assert abs((box[1] + box[3]) / 2 - (32 + index * 25)) < 16
