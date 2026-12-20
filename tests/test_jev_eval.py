"""Offline evaluator tests: injected perception functions and synthetic images only."""
from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from agent_kit.jev_types import Box, noul
from fake_typesafe import FakeTransport


@pytest.fixture
def evaluator():
    return importlib.import_module("wireless_kvm.jev_eval")


def located(*, accepted=True, point=(0.2, 0.2), latency=10, code=None, verification=None):
    return SimpleNamespace(accepted=accepted, code=code, point=point if accepted else None,
        box=Box(0.1, 0.1, 0.3, 0.3, 0.9) if accepted else None,
        presence=0.95 if accepted else 0.1, latency_ms=latency, requests=2,
        verification=(.99 if accepted else None) if verification is None else verification)


@pytest.mark.parametrize("args", [[], ["--key-file", "fake-unused"], ["--send-screens"]])
def test_requires_explicit_flags_before_client(evaluator, args):
    calls = []
    with pytest.raises(SystemExit) as error:
        evaluator.main(["--labels", "unread-labels.json", *args], client_factory=lambda *a, **k: calls.append(a))
    assert error.value.code == 2 and not calls


def test_summary_arithmetic_and_private_output(evaluator, tmp_path):
    image_path = tmp_path / "private-image-name.png"
    Image.new("RGB", (400, 300)).save(image_path)
    sub_dir = tmp_path / "private-subdir"
    sub_dir.mkdir()
    second_image = sub_dir / "second-private.png"
    Image.new("RGB", (400, 300)).save(second_image)
    private = "private-sensitive-test-text"
    labels = [{"image": image_path.name, "os": "windows", "theme": private,
        "targets": [{"describe": private, "box": [0.1, 0.1, 0.3, 0.3]}]*3,
        "see": [{"statement": private, "truth": True}, {"statement": private, "truth": False}],
        "absent": [private]*2},
        {"image": "private-subdir/second-private.png", "os": "linux", "theme": "dark", "targets": [],
         "see": [{"statement": private, "truth": True}], "absent": []}]
    results = iter([located(latency=10), located(point=(0.8, 0.8), latency=20),
        located(accepted=False, code="target_not_found", latency=30),
        located(latency=40), located(accepted=False, code="target_not_found", latency=50)])
    checks = iter([SimpleNamespace(value=0.9, decision="pass", latency_ms=60),
        SimpleNamespace(value=0.9, decision="pass", latency_ms=70),
        SimpleNamespace(value=0.5, decision="uncertain", latency_ms=80)])
    output = evaluator.evaluate(labels, object(), base_dir=tmp_path,
        locate=lambda *a, **k: next(results), see=lambda *a, **k: next(checks))
    overall = output["summary"]["overall"]
    assert overall["target_count"] == 3
    assert overall["accepted_rate"] == pytest.approx(2/3)
    assert overall["verified_accept_rate"] == pytest.approx(2/3)
    assert overall["unverified_refusals"] == 0
    assert overall["centre_hit_rate"] == 0.5
    assert overall["wrong_accept_count"] == 1
    assert overall["absent_false_positive_rate"] == 0.5
    assert overall["see_accuracy"] == pytest.approx(1/3)
    assert overall["p50_latency_ms"] == 45
    assert overall["p95_latency_ms"] == pytest.approx(76.5)
    assert output["summary"]["by_os"]["windows"]["see_accuracy"] == 0.5
    assert output["summary"]["by_os"]["linux"]["target_count"] == 0
    assert output["summary"]["by_os"]["linux"]["accepted_rate"] is None
    target = output["items"]["0"]["targets"]["0"]
    assert target["centre_hit"] is True and target["iou"] == pytest.approx(1)
    assert target["verification"] == .99
    assert target["presence"] == 0.95 and target["box_confidence"] == 0.9
    assert output["items"]["0"]["targets"]["2"]["code"] == "target_not_found"
    assert output["items"]["1"]["see"]["0"]["decision"] == "uncertain"
    serialized = json.dumps(output)
    assert private not in serialized and str(tmp_path) not in serialized
    assert image_path.name not in serialized
    assert "describe" not in serialized and "statement" not in serialized and "image" not in serialized


def test_cli_fake_transport_outputs_summary_only(evaluator, tmp_path, capsys):
    from agent_kit.jev import JevClient

    path = tmp_path / "private-name.png"
    Image.new("RGB", (300, 300)).save(path)
    labels = tmp_path / "labels.json"
    labels.write_text(json.dumps([{"image": path.name, "os": "other", "theme": "light",
        "targets": [{"describe": "private description", "box": [0.1, 0.1, 0.3, 0.3]}],
        "see": [], "absent": []}]), encoding="utf-8")
    fake_key = tmp_path / "fake-key.txt"
    fake_key.write_text("obviously-fake-evaluation-key", encoding="ascii")
    transport = FakeTransport()

    def client_factory(key_file):
        return JevClient(key_file, transport=transport)

    def locate(asker, image, describe, thresholds):
        asker.ask(image, {"visible": noul("synthetic test")})
        return located()

    destination = tmp_path / "nested" / "result.json"
    assert evaluator.main(["--key-file", str(fake_key), "--send-screens", "--labels", str(labels),
        "--out", str(destination)], client_factory=client_factory, locate=locate, see=lambda *a: None) == 0
    report = json.loads(destination.read_text(encoding="utf-8"))
    printed = capsys.readouterr().out
    assert json.loads(printed) == report["summary"]
    assert len(transport.calls) == 1
    assert "private" not in destination.read_text(encoding="utf-8") + printed


def test_synthetic_generator_valid_and_deterministic(evaluator, tmp_path):
    a, b, c = (tmp_path / name for name in ("a", "b", "c"))
    label_a = evaluator.generate_synthetic(a, seed=17)
    label_b = evaluator.generate_synthetic(b, seed=17)
    label_c = evaluator.generate_synthetic(c, seed=18)
    assert Path(label_a).read_bytes() == Path(label_b).read_bytes()
    labels = json.loads(Path(label_a).read_text(encoding="utf-8"))
    assert len(labels) == 12
    assert {item["os"] for item in labels} == {"windows", "linux", "macos"}
    assert {item["theme"] for item in labels} == {"light", "dark"}
    sizes = set()
    changed_seed = False
    for item in labels:
        image_a = a / item["image"]
        assert image_a.read_bytes() == (b / item["image"]).read_bytes()
        changed_seed |= image_a.read_bytes() != (c / item["image"]).read_bytes()
        with Image.open(image_a) as image:
            sizes.add(image.size)
            small_icons = 0
            for target in item["targets"]:
                left, top, right, bottom = target["box"]
                assert 0 <= left < right <= 1 and 0 <= top < bottom <= 1
                small_icons += 15.99 <= (right-left)*image.width <= 24.01 and 15.99 <= (bottom-top)*image.height <= 24.01
            assert small_icons >= 1
        assert item["absent"] and {entry["truth"] for entry in item["see"]} == {True, False}
    assert sizes == {(1920, 1080), (1366, 768)}
    assert changed_seed and Path(label_c).exists()


@pytest.mark.parametrize("change", [
    {"os": "private OS text"}, {"targets": [{"describe": "x", "box": [-1, 0, 1, 1]}]},
    {"see": [{"statement": "x", "truth": "true"}]},
])
def test_validate_all_labels_before_any_request(evaluator, tmp_path, change):
    path = tmp_path / "synthetic.png"
    Image.new("RGB", (300, 300)).save(path)
    good = {"image": path.name, "os": "other", "theme": "light", "targets": [], "see": [], "absent": []}
    calls = []
    with pytest.raises(ValueError):
        evaluator.evaluate([good, {**good, **change}], object(), base_dir=tmp_path,
            locate=lambda *a, **k: calls.append(a), see=lambda *a, **k: calls.append(a))
    assert not calls



def test_verification_metrics_per_os_and_no_wrong_accept_before_gate(evaluator, tmp_path):
    path = tmp_path / "synthetic.png"
    Image.new("RGB", (400, 300)).save(path)
    labels = [{"image": path.name, "os": os_name, "theme": "light",
               "targets": [{"describe": "private target", "box": [.1, .1, .3, .3]}] * 3,
               "see": [], "absent": []} for os_name in ("linux", "windows")]
    results = iter([
        located(verification=.85),
        located(accepted=False, code="unverified_target", verification=.8499),
        located(point=(.8, .8), verification=.9),
    ] * 2)
    output = evaluator.evaluate(labels, object(), base_dir=tmp_path,
        locate=lambda *a: next(results), see=lambda *a: None)
    for summary in output["summary"]["by_os"].values():
        assert summary["verified_accept_rate"] == pytest.approx(2/3)
        assert summary["unverified_refusals"] == 1
        assert summary["wrong_accept_count"] == 1
    summary = output["summary"]["overall"]
    assert summary["verified_accept_rate"] == pytest.approx(2/3)
    assert summary["unverified_refusals"] == 2 and summary["wrong_accept_count"] == 2
    assert output["items"]["0"]["targets"]["1"]["verification"] == .8499
    assert "private target" not in json.dumps(output)


def test_empty_and_error_verification_metrics(evaluator, tmp_path):
    from agent_kit.jev_types import JevError
    assert evaluator.evaluate([], object())["summary"]["overall"]["verified_accept_rate"] is None
    path = tmp_path / "synthetic.png"
    Image.new("RGB", (400, 300)).save(path)
    labels = [{"image": path.name, "os": "other", "theme": "light",
               "targets": [{"describe": "button", "box": [.1, .1, .3, .3]}],
               "see": [], "absent": []}]

    def error(*args):
        raise JevError("timeout")

    output = evaluator.evaluate(labels, object(), base_dir=tmp_path, locate=error, see=lambda *a: None)
    assert output["items"]["0"]["targets"]["0"]["verification"] is None
    assert output["summary"]["overall"]["verified_accept_rate"] == 0
    assert output["summary"]["overall"]["wrong_accept_count"] == 0
    assert output["summary"]["overall"]["unverified_refusals"] == 0
