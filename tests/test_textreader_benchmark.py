"""Synthetic OCR benchmark fixture/recall accounting, independent of phone tests."""
from agent_kit.perception import Detection


def test_resolution_benchmark_covers_small_text_without_external_images():
    from benchmark_textreader import resolution_cases, exact_recall
    cases = list(resolution_cases())
    assert len(cases) == 26
    assert all(image.size == (1920, 1080) for _, image, _ in cases)
    for count in (6, 40, 120):
        for size in (13, 14, 15, 16):
            for theme in ("dark", "light"):
                _, _, expected = next(case for case in cases
                                      if case[0] == f"{theme}-{size}px-{count}lines")
                assert len(expected) == count and len(set(expected)) == count
    assert exact_recall([Detection("A", (0, 0, 10, 10), 1)], ["A", "B"]) == .5
    assert exact_recall([Detection("a", (0, 0, 10, 10), 1)], ["A"]) == 0
    for _, image, _ in cases:
        image.close()



def fake_ocr(monkeypatch, module):
    from types import SimpleNamespace
    calls = []

    class Detector:
        def __init__(self):
            self._engine = SimpleNamespace(cfg=SimpleNamespace(
                Det=SimpleNamespace(limit_side_len=1920)))

        def __call__(self, image):
            limit = self._engine.cfg.Det.limit_side_len
            calls.append((limit, image.size))
            if limit == 960:
                return [Detection("Whole", (1, 1, 30, 10), 1),
                        Detection("line", (1, 15, 30, 25), 1)]
            return [Detection("Whole line", (1, 1, 30, 10), 1),
                    Detection("Other line", (1, 15, 30, 25), 1)]

    monkeypatch.setattr(module, "_FastDetector", Detector)
    times = iter([10, 30] * 100)
    monkeypatch.setattr(module, "_milliseconds", lambda f: (next(times), f()))
    return calls


def test_local_image_benchmark_measures_cold_reads_and_whole_line_matches(tmp_path, monkeypatch):
    import benchmark_textreader as module
    from PIL import Image
    path = tmp_path / "generated-panel.png"
    with Image.new("RGB", (100, 50), "white") as image:
        image.save(path)
    calls = fake_ocr(monkeypatch, module)
    report = module.image_benchmark(path, expected=["Whole line", "Other line", "missing"],
                                    repeats=2, limits=(1920, 960))
    full, split = report["records"]
    assert full["limit_side_len"] == 1920 and split["limit_side_len"] == 960
    assert full["lines_read"] == split["lines_read"] == [2, 2]
    assert full["exact_matches"] == [2, 2] and split["exact_matches"] == [0, 0]
    assert full["median_ms"] == split["median_ms"] == 20
    assert report["expected_lines"] == 3
    # Warm models separately, then perform both image reads with distinct bindings.
    assert calls.count((1920, (100, 50))) == calls.count((960, (100, 50))) == 2
    import json
    output = json.dumps(report)
    assert str(path) not in output and "Whole line" not in output and "missing" not in output


def test_image_cli_defaults_to_1920_and_omits_private_text(tmp_path, monkeypatch, capsys):
    import json
    import benchmark_textreader as module
    from PIL import Image
    path = tmp_path / "generated-panel.png"
    with Image.new("RGB", (100, 50), "white") as image:
        image.save(path)
    fake_ocr(monkeypatch, module)
    assert module.main(["--image", str(path), "--expected", '["Whole line"]']) == 0
    output = capsys.readouterr().out
    report = json.loads(output)
    assert [row["limit_side_len"] for row in report["records"]] == [1920]
    assert report["records"][0]["exact_matches"] == [1, 1]
    assert "Whole line" not in output and str(path) not in output


def test_image_cli_sizes_and_optional_expected(tmp_path, monkeypatch, capsys):
    import json
    import benchmark_textreader as module
    from PIL import Image
    path = tmp_path / "generated-panel.png"
    with Image.new("RGB", (100, 50), "white") as image:
        image.save(path)
    fake_ocr(monkeypatch, module)
    assert module.main(["--image", str(path), "--sizes", "--repeats", "1"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [row["limit_side_len"] for row in report["records"]] == [1920, 1600, 1280, 960]
    assert report["expected_lines"] is None
    assert all(row["exact_matches"] is None for row in report["records"])


def test_image_cli_expected_requires_an_image_and_json_string_array(monkeypatch, capsys):
    import pytest
    import benchmark_textreader as module
    for args in (["--expected", '["private label"]'],
                 ["--image", "unused", "--expected", '"private label"'],
                 ["--image", "unused", "--expected", '[1]'],
                 ["--image", "unused", "--expected", "invalid private label"]):
        with pytest.raises(SystemExit) as caught:
            module.main(args)
        assert caught.value.code == 2
        assert "private label" not in capsys.readouterr().err


def test_synthetic_size_report_does_not_recommend_a_detector(monkeypatch):
    import benchmark_textreader as module
    from PIL import Image
    fake_ocr(monkeypatch, module)
    image = Image.new("RGB", (100, 50), "white")
    monkeypatch.setattr(module, "resolution_cases",
                        lambda: iter([("synthetic", image, ["Whole line"])]))
    report = module.resolution_benchmark(1)
    assert "must not be used to pick a detector size" in report["limitation"]
    assert "fastest_preserving_baseline_labels" not in report
