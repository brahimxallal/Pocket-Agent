"""Fast observations retain capture/action safety without invoking OCR."""
import base64
import io

import pytest
from PIL import Image

from agent_kit.action_safety import ApprovalStore
from agent_kit.agentic_server import AgenticMcpServer
from agent_kit.kvm_client import Screenshot
from agent_kit.perception import Detection, PerceptionEngine


class FakeClient:
    def __init__(self):
        self.epoch, self.n, self.color = "epoch", 0, "white"
        self.capture_options, self.actions = [], []
        self.status_fields, self.frame_data = {}, None

    def status(self):
        return {"agent": {"control_epoch": self.epoch, "paused": False, **self.status_fields}}

    def screenshot(self, **options):
        self.capture_options.append(options)
        self.n += 1
        encoded = io.BytesIO()
        Image.new("RGB", (100, 50), self.color).save(encoded, format="PNG")
        return Screenshot(self.frame_data if self.frame_data is not None else encoded.getvalue(),
            "image/png", 100, 50, 1000, 500, 0, observation_id=f"obs-{self.n}",
            control_epoch=self.epoch, source_generation="source", freshness="fresh",
            crop_x=200, crop_y=100, crop_w=400, crop_h=200)

    def key(self, keys, **context):
        self.actions.append((keys, context))
        return {"ok": True, "status": "done", "input_acknowledged": True,
                "outcome_known": True, "request_id": context["request_id"]}


def call(server, name, **args):
    return server.call_tool({"name": name, "arguments": args})


@pytest.fixture
def system(tmp_path):
    calls = []
    client = FakeClient()
    perception = PerceptionEngine(detector=lambda image: (
        calls.append(image.size) or [Detection("Save", (10, 10, 30, 20), .99)]))
    server = AgenticMcpServer(client, perception=perception,
        approvals=ApprovalStore(tmp_path / "approvals.sqlite3"), autonomy="full")
    return server, client, calls


def test_image_only_returns_bound_unmarked_pixels_without_ocr(system):
    server, client, calls = system
    response = call(server, "observe", ocr=False)
    assert not response["isError"]
    data = response["structuredContent"]
    assert not calls
    assert data["marks"] == [] and data["detector"] == "none"
    assert data["risk_flags"] == ["screen_text_not_checked"]
    assert data["control_epoch"] == client.epoch
    assert data["roi"] == [200, 100, 400, 200]
    assert data["scale_to_screen"] == [4, 4]
    image = next(c for c in response["content"] if c["type"] == "image")
    with Image.open(io.BytesIO(base64.b64decode(image["data"]))) as pixels:
        assert pixels.size == (100, 50) and pixels.getpixel((10, 10)) == (255, 255, 255)
    assert data["observation_id"] in server._marked


def test_ocr_is_default_and_explicit_roi_still_gets_marks(system):
    server, client, calls = system
    default = call(server, "observe")["structuredContent"]
    roi = call(server, "observe", ocr=True, roi=[200, 100, 400, 200])["structuredContent"]
    assert len(calls) == 2 and default["marks"][0]["text"] == "Save"
    assert roi["marks"][0]["text"] == "Save"
    assert client.capture_options[-1]["roi"] == [200, 100, 400, 200]


def test_image_only_key_keeps_exact_revalidation_and_fast_post_image(system):
    server, client, calls = system
    data = call(server, "observe", ocr=False)["structuredContent"]
    response = call(server, "act", action="key", keys="ENTER", observation_id=data["observation_id"])
    assert not response["isError"], response
    assert len(client.actions) == 1 and client.n == 3 and not calls
    assert response["structuredContent"]["observation"]["detector"] == "none"


def test_ocr_observation_can_request_a_fast_post_action_image(system):
    server, client, calls = system
    data = call(server, "observe")["structuredContent"]
    response = call(server, "act", action="key", keys="ENTER",
                    observation_id=data["observation_id"], post_ocr=False)["structuredContent"]
    assert response["ok"] and len(client.actions) == 1 and client.n == 3
    assert len(calls) == 1 and response["observation"]["marks"] == []


@pytest.mark.parametrize("changed", [None, "pixels", "epoch"])
def test_slow_ocr_can_only_bind_marks_to_a_new_matching_capture(system, changed):
    server, client, calls = system
    now = [0.0]
    server.clock = lambda: now[0]
    detector = server.perception.detector

    def slow_detector(image):
        now[0] += 31
        if changed == "pixels":
            client.color = "black"
        if changed == "epoch":
            client.epoch = "new-epoch"
        return detector(image)

    server.perception.detector = slow_detector
    observed = call(server, "observe")
    if changed == "epoch":
        assert observed["isError"] and not server._marked and not client.actions
        return
    data = observed["structuredContent"]
    assert client.n == 2 and len(calls) == 1 and data["marks"][0]["text"] == "Save"
    assert not call(server, "act", action="key", keys="ENTER",
                    observation_id="obs-1").get("structuredContent", {}).get("ok")
    assert not client.actions
    if changed == "pixels":
        assert not data["observation_actionable"]
        assert data["observation_blocker"]["code"] == "screen_changed_during_ocr"
        assert not server._marked
    else:
        assert data["observation_id"] == "obs-2"
        now[0] += 10
        response = call(server, "act", action="key", keys="ENTER",
                        observation_id="obs-2", post_ocr=False)["structuredContent"]
        assert response["ok"] and len(client.actions) == 1


def test_refreshed_observation_keeps_the_same_lifetime(system):
    server, client, _ = system
    now = [0.0]
    server.clock = lambda: now[0]
    detector = server.perception.detector

    def slow_detector(image):
        now[0] += 28
        return detector(image)

    server.perception.detector = slow_detector
    data = call(server, "observe")["structuredContent"]
    assert data["observation_id"] == "obs-2"
    now[0] += 30
    assert call(server, "act", action="key", keys="ENTER",
                observation_id=data["observation_id"])["isError"]
    assert not client.actions


@pytest.mark.parametrize("change", ["pixels", "epoch", "pause"])
def test_image_only_cannot_bypass_action_revalidation(system, change):
    server, client, calls = system
    data = call(server, "observe", ocr=False)["structuredContent"]
    if change == "pixels":
        client.color = "black"
    elif change == "epoch":
        client.epoch = "changed"
    else:
        client.status_fields["paused"] = True
    assert call(server, "act", action="key", keys="ENTER",
                observation_id=data["observation_id"])["isError"]
    assert not client.actions and not calls


def test_image_only_cannot_invent_pointer_marks(system):
    server, client, _ = system
    data = call(server, "observe", ocr=False)["structuredContent"]
    assert call(server, "act", action="click", mark_id=1,
                observation_id=data["observation_id"])["isError"]
    assert not client.actions


def test_image_only_validates_pixels_and_cancellation(system, monkeypatch):
    server, client, calls = system
    client.frame_data = b"not an image"
    assert call(server, "observe", ocr=False)["isError"]
    assert not server._marked and not calls
    client.frame_data = None
    screenshot = client.screenshot
    def cancel_after_capture(**kwargs):
        shot = screenshot(**kwargs)
        server.cancelled.set()
        return shot
    monkeypatch.setattr(client, "screenshot", cancel_after_capture)
    assert call(server, "observe", ocr=False)["isError"]
    assert not server._marked


def test_image_only_find_is_rejected_before_capture(system):
    server, client, calls = system
    assert call(server, "observe", ocr=False, find="Save")["isError"]
    assert not client.capture_options and not calls


def test_empty_observe_is_rejected_before_capture(tmp_path):
    from test_agentic_engine import server, tool
    instance, _, device, _ = server(tmp_path)
    assert tool(instance, "observe", ocr=False, image=False)["isError"]
    assert not device.calls
