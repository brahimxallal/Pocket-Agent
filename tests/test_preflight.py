"""Synthetic preflight; injected readers never load a model or capture a screen."""

import importlib
import json
from types import SimpleNamespace

import pytest

NAMES = ("numpy", "PIL", "onnxruntime", "cv2", "rapidocr", "yaml", "shapely", "pyclipper")


def preflight():
    return importlib.import_module("wireless_kvm.preflight")


def importer(name):
    assert name in NAMES
    return SimpleNamespace(__version__="1.2.3", get_available_providers=lambda: ["CPUExecutionProvider"])


def test_identity_imports_memory_and_termux(tmp_path):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 4000000 kB\nMemFree: 100 kB\nMemAvailable: 123456 kB\n")
    report = preflight().collect(importer=importer, meminfo=meminfo,
                                 environ={"PREFIX": "/data/data/com.termux/files/usr"})
    assert set(report) == {"python", "platform", "termux", "cpu_count", "memory_kb", "imports",
                           "onnxruntime_providers", "openssl", "sqlite"}
    assert set(report["python"]) == {"version", "implementation"}
    assert set(report["platform"]) == {"system", "machine", "release"}
    assert report["termux"] is True
    assert report["memory_kb"] == {"total": 4000000, "available": 123456}
    assert report["onnxruntime_providers"] == ["CPUExecutionProvider"]
    assert report["openssl"] and report["sqlite"]
    assert report["imports"] == {name: {"ok": True, "version": "1.2.3", "error": None} for name in NAMES}


@pytest.mark.parametrize("prefix", ["", "/usr", "/fake/com.termuxish/usr"])
def test_non_termux_and_missing_memory(tmp_path, prefix):
    report = preflight().collect(importer=importer, meminfo=tmp_path / "absent",
                                 environ={"PREFIX": prefix})
    assert report["memory_kb"] is None
    assert report["termux"] is False


def test_import_errors_are_types_only_and_prevent_ocr(tmp_path, capsys):
    def missing(name):
        print("noisy dependency")
        if name == "onnxruntime":
            raise ImportError("private filename and credential must not escape")
        return importer(name)

    def no_reader():
        pytest.fail("reader must not start with missing dependencies")

    assert preflight().main(["--ocr"], importer=missing, reader_factory=no_reader,
                            meminfo=tmp_path / "absent", environ={}) == 1
    output = capsys.readouterr().out
    report = json.loads(output)
    assert "private filename" not in output and "noisy" not in output
    assert report["imports"]["onnxruntime"] == {"ok": False, "version": None, "error": "ImportError"}
    assert report["onnxruntime_providers"] == []


def test_ocr_cold_warm_and_unchanged_reads(tmp_path, capsys):
    pytest.importorskip("PIL")
    calls = []
    ticks = iter(range(24))

    class Reader:
        def __init__(self):
            calls.append("load")

        def read(self, image, *, roi=None, binding=None):
            assert image.mode == "RGB"
            calls.append((roi, binding))
            return (object(), object())

    assert preflight().main(["--ocr"], importer=importer, reader_factory=Reader,
                            clock=lambda: next(ticks), meminfo=tmp_path / "absent", environ={}) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ocr"]["lines"] == 2
    assert report["ocr"]["first_ms"] == 1000
    assert report["ocr"]["warm_roi_ms"] == [1000] * 5
    assert report["ocr"]["unchanged_ms"] == [1000] * 5
    assert calls[0] == "load"
    assert len(calls) == 12
    for index in range(2, 12, 2):
        assert calls[index] == calls[index + 1]
        assert calls[index][0] == (64, 64, 600, 160)
        if index > 2:
            assert calls[index][1] != calls[index - 2][1]


@pytest.mark.parametrize("raises", [False, True])
def test_ocr_no_lines_or_exception_is_failure(tmp_path, capsys, raises):
    pytest.importorskip("PIL")

    class Reader:
        def read(self, *args, **kwargs):
            if raises:
                raise RuntimeError("do not print this content")
            return ()

    assert preflight().main(["--ocr"], importer=importer, reader_factory=Reader,
                            meminfo=tmp_path / "absent", environ={}) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["ocr"]["lines"] == 0
    if raises:
        assert report["ocr"]["error"] == "RuntimeError"


def test_no_ocr_does_not_instantiate_reader(tmp_path, capsys):
    def no_reader():
        pytest.fail("plain preflight must not instantiate OCR")

    assert preflight().main([], importer=importer, reader_factory=no_reader,
                            meminfo=tmp_path / "absent", environ={}) == 0
    assert "ocr" not in json.loads(capsys.readouterr().out)
