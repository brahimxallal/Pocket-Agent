"""The compact agent through the real wireless bridge; synthetic devices only."""
import io
import json
import threading

import pytest
from PIL import Image

from agent_kit.action_safety import ApprovalStore
from agent_kit.agentic_server import AgenticMcpServer
from agent_kit.kvm_client import LocalKVMError
from agent_kit.perception import Detection, PerceptionEngine
from agent_kit.retrieval import RetrievalService
from test_wireless import FakeDevice
from wireless_kvm.bridge import Bridge


class ScreenDevice(FakeDevice):
    def __init__(self):
        super().__init__(capture=True, promicro=True)
        self.status_response.update(killed=False, video={"streaming": True, "width": 320, "height": 180})
        stream = io.BytesIO()
        Image.new("RGB", (320, 180), "white").save(stream, "JPEG")
        self.image = stream.getvalue()

    def request(self, method, path, body=b""):
        result = super().request(method, path, body)
        if path.startswith("/frame"):
            self.frame_id += 1
            return None, {"x-frame-id": str(self.frame_id), "x-frame-age-ms": "1",
                          "x-boot-id": self.status_response["boot_id"]}, self.image
        return result


def client():
    from agent_kit.wireless_client import WirelessAgentClient
    device = ScreenDevice()
    return WirelessAgentClient(Bridge(device), layout="fr"), device


def context(c):
    shot = c.screenshot(format="png")
    return {"observation_id": shot.observation_id, "control_epoch": shot.control_epoch,
            "request_id": "request-1"}


def commands(d):
    return [json.loads(body) for _, path, body in d.calls if path == "/command"]


def tool(server, name, **args):
    return server.call_tool({"name": name, "arguments": args})


def test_observe_does_not_connect_and_input_requires_explicit_resume():
    c, d = client()
    assert c.status()["agent"]["paused"]
    ctx = context(c)
    with pytest.raises(LocalKVMError):
        c.key("Enter", **ctx)
    assert not commands(d) and not any(p == "/connect" for _, p, _ in d.calls)
    assert c.resume()["agent"]["paused"] is False
    assert any(p == "/connect" for _, p, _ in d.calls)
    with pytest.raises(LocalKVMError):
        c.key("Enter", **ctx)
    result = c.key("Enter", **context(c))
    assert result["ok"] and result["input_acknowledged"]


def test_startup_pause_is_distinct_from_explicit_stop_and_never_resumes_itself():
    c, d = client()
    assert c.status()["agent"]["startup_pause"] is True
    assert c.local_state()["agent"]["paused"] is True
    assert not commands(d) and not any(p == "/connect" for _, p, _ in d.calls)
    assert c.pause()["agent"]["startup_pause"] is False
    assert c.status()["agent"]["startup_pause"] is False
    assert c.resume()["agent"]["startup_pause"] is False
    assert c.pause()["agent"]["startup_pause"] is False


def test_failed_initial_status_requires_explicit_recovery_not_startup_permission():
    c, d = client()
    d.request = lambda *args, **kwargs: (_ for _ in ()).throw(OSError("synthetic offline"))
    with pytest.raises(LocalKVMError):
        c.status()
    assert c.local_state()["agent"]["startup_pause"] is False
    assert c.local_state()["agent"]["paused"] is True


def test_initial_status_distinguishes_reachability_from_control_acquisition():
    c, d = client()
    local = c.local_state()
    assert local["link"].get("reachable") is None
    status = c.status()
    assert status["link"].get("reachable") is True
    assert status["link"]["state"] == "idle"
    assert status["link"]["hid"] is False
    assert status["agent"]["startup_pause"] is True
    assert not any(path == "/connect" for _, path, _ in d.calls)
    assert c.resume()["link"]["state"] == "up"


@pytest.mark.parametrize("method", ["screenshot", "frame"])
def test_rejected_frame_preserves_safe_reason_without_input(method):
    c, d = client()
    request = d.request

    def stale_frame(verb, path, body=b""):
        result, headers, data = request(verb, path, body)
        if path.startswith("/frame?"):
            headers["x-frame-age-ms"] = "2000"
        return result, headers, data

    d.request = stale_frame
    with pytest.raises(LocalKVMError) as caught:
        getattr(c, method)()
    assert caught.value.code == "no_screen"
    assert caught.value.body.get("capture_reason") == "frame_stale"
    assert "Agent window" not in caught.value.hint
    assert not commands(d)


@pytest.mark.parametrize("error,reason", [
    (TimeoutError("invented-private-sentinel"), "capture_timeout"),
    (OSError(113, "invented-private-sentinel"), "capture_transport"),
    (ValueError("invented-private-sentinel"), "capture_failed"),
])
def test_capture_failure_does_not_misdiagnose_network_or_device_as_corrupt(error, reason):
    c, d = client()

    def fail_frame(**kwargs):
        raise error

    c.bridge.screenshot = fail_frame
    with pytest.raises(LocalKVMError) as caught:
        c.screenshot()
    assert caught.value.body.get("capture_reason") == reason
    assert "invented-private-sentinel" not in str(caught.value)
    assert not commands(d)


def test_killed_device_is_not_reported_as_idle_startup():
    c, d = client()
    d.status_response["killed"] = True
    status = c.status()
    assert status["link"]["reachable"] is True
    assert status["link"]["state"] == "down"
    assert status["agent"]["killed"] is True


def test_capture_crop_scale_and_boot_binding():
    c, d = client()
    c.resume()
    shot = c.screenshot(format="png", max_width=80, roi=[40, 20, 160, 80])
    assert (shot.image_w, shot.image_h) == (80, 40)
    assert (shot.screen_w, shot.screen_h) == (320, 180)
    assert shot.roi == (40, 20, 160, 80) and shot.freshness == "fresh"
    assert shot.source_generation and shot.control_epoch and shot.observation_id
    assert Image.open(io.BytesIO(shot.data)).size == (80, 40)
    d.status_response["boot_id"] = "c" * 32
    with pytest.raises(LocalKVMError):
        c.click(.5, .5, space="norm", observation_id=shot.observation_id,
                control_epoch=shot.control_epoch, request_id="reboot")
    assert not commands(d)


def test_capture_epoch_change_pauses_and_invalidates_without_replay():
    c, d = client()
    d.status_response["video"]["capture_epoch"] = 1
    c.resume()
    shot = c.screenshot()
    d.status_response["video"]["capture_epoch"] = 2
    status = c.status()
    assert status["agent"]["paused"]
    assert status["agent"]["control_epoch"] != shot.control_epoch
    assert c._source is None
    with pytest.raises(LocalKVMError):
        c.key("Enter", observation_id=shot.observation_id, control_epoch=shot.control_epoch,
              request_id="old-capture")
    assert c.status()["agent"]["paused"] and not commands(d)
    assert not c.resume()["agent"]["paused"]
    assert c.screenshot().source_generation != shot.source_generation


def test_old_firmware_without_capture_epoch_remains_compatible():
    c, d = client()
    assert "capture_epoch" not in d.status_response["video"]
    c.resume()
    shot = c.screenshot()
    assert not c.status()["agent"]["paused"]
    assert c.key("Enter", observation_id=shot.observation_id, control_epoch=shot.control_epoch,
                 request_id="legacy-capture")["ok"]


def test_epoch_change_during_download_returns_no_observation():
    c, d = client()
    d.status_response["video"]["capture_epoch"] = 1
    c.resume()
    original = d.request

    def changed(method, path, body=b""):
        result = original(method, path, body)
        if path.startswith("/frame?"):
            d.status_response["video"]["capture_epoch"] = 2
        return result
    d.request = changed
    with pytest.raises(LocalKVMError, match="Capture changed"):
        c.screenshot()
    assert c.local_state()["agent"]["paused"] and c._source is None and not commands(d)


@pytest.mark.parametrize("capture_epoch", [None, 1])
def test_v3_capture_extension_is_optional_and_pauses_on_change(capture_epoch):
    from agent_kit.wireless_client import WirelessAgentClient
    from wireless_fake_v3 import FakeDeviceV3
    d = FakeDeviceV3()
    d.capture_epoch = capture_epoch
    c = WirelessAgentClient(Bridge(d), layout="fr")
    c.resume()
    shot = c.screenshot()
    if capture_epoch is not None:
        d.capture_epoch += 1
        assert c.status()["agent"]["paused"]
        assert c.local_state()["agent"]["control_epoch"] != shot.control_epoch
    else:
        assert not c.status()["agent"]["paused"]
    assert not d.reports


@pytest.mark.parametrize("capture_method", ["screenshot", "frame"])
def test_power_cycle_guidance_is_specific_and_never_auto_resumes(capture_method):
    c, d = client()
    c.resume()
    context(c)
    d.status_response["video"].update(streaming=False, state="power_cycle_required")
    assert c.status()["agent"]["paused"]
    with pytest.raises(LocalKVMError, match="power_cycle_required"):
        getattr(c, capture_method)()
    d.status_response["video"].update(streaming=True, state="fresh")
    assert c.status()["agent"]["paused"] and not commands(d)


@pytest.mark.parametrize("name,args,kwargs", [
    ("click", (.2, .3), {"space": "norm"}),
    ("double_click", (.2, .3), {"space": "norm"}),
    ("move", (.7, .8), {"space": "norm"}),
    ("drag", (.1, .2, .8, .9), {"space": "norm"}),
    ("scroll", (), {"direction": "down", "amount": 3}),
    ("scroll", (), {"direction": "up", "amount": 2, "x": .4, "y": .5, "space": "norm"}),
    ("key", ("ctrl+shift+Escape",), {}),
    ("key", (["CTRL", "A"],), {}),
    ("type_text", ("école",), {}),
])
def test_compact_actions_keep_results_and_never_repeat(name, args, kwargs):
    c, d = client()
    c.resume()
    ctx = context(c)
    first = getattr(c, name)(*args, **kwargs, **ctx)
    assert first["status"] == "done" and first["outcome_known"]
    before = len(commands(d))
    assert getattr(c, name)(*args, **kwargs, **ctx) == first
    assert c.request_status(ctx["request_id"]) == first
    assert c.ticket(first["ticket"]) == first
    assert len(commands(d)) == before
    assert not c.bridge.held and not c.bridge.buttons


def test_uncertain_input_retained_and_no_new_input_until_reconnect():
    c, d = client()
    c.resume()
    ctx = context(c)
    original = d.request
    def lose_ack(method, path, body=b""):
        if path == "/command":
            original(method, path, body)
            raise TimeoutError("synthetic failure")
        return original(method, path, body)
    d.request = lose_ack
    result = c.key("Enter", **ctx)
    assert result["status"] == "failed" and not result["outcome_known"]
    assert c.key("Enter", **ctx) == result
    assert len(commands(d)) == 1
    with pytest.raises(LocalKVMError):
        c.key("Enter", **dict(context(c), request_id="new"))
    assert len(commands(d)) == 1


def test_absolute_unavailable_fails_before_input():
    c, d = client()
    d.connect_response["absolute_pointer"].update(ready=False, promicro=False, reason="legacy_promicro")
    d.status_response["absolute_pointer"].update(ready=False, promicro=False, reason="legacy_promicro")
    c.resume()
    with pytest.raises(LocalKVMError):
        c.click(.5, .5, space="norm", **context(c))
    assert not commands(d)


def test_pause_interrupts_active_input_and_invalidates_observation():
    c, d = client()
    c.resume()
    ctx = context(c)
    entered, unblock = threading.Event(), threading.Event()
    original = d.request
    def slow(method, path, body=b""):
        result = original(method, path, body)
        if path == "/command":
            entered.set()
            assert unblock.wait(3)
        return result
    d.request = slow
    results = []
    worker = threading.Thread(target=lambda: results.append(c.type_text("hello", **ctx)))
    worker.start()
    assert entered.wait(2)
    stopper = threading.Thread(target=c.pause)
    stopper.start()
    assert c.bridge.cancelled.wait(1)
    unblock.set()
    worker.join(3)
    stopper.join(3)
    assert not worker.is_alive() and not stopper.is_alive()
    assert results and not results[0]["ok"] and len(commands(d)) == 1
    assert c.status()["agent"]["paused"]
    assert d.calls[-2][1] == "/release"


@pytest.mark.parametrize("autonomy", ["off", "full"])
def test_compact_ocr_act_post_observation_and_retrieval(tmp_path, autonomy):
    c, d = client()
    c.resume()
    store = ApprovalStore(tmp_path / "approvals.sqlite3")
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "guide.txt").write_text("Save stores the document locally.")
    server = AgenticMcpServer(c, approvals=store, autonomy=autonomy,
        perception=PerceptionEngine(detector=lambda _: [Detection("Save", (20, 20, 60, 40), .99)]),
        retrieval=RetrievalService(corpus))
    observed = tool(server, "observe")["structuredContent"]
    args = {"action": "click", "observation_id": observed["observation_id"], "mark_id": 1}
    if autonomy == "off":
        pending = tool(server, "act", **args)["structuredContent"]["approval"]
        assert not commands(d)
        store.approve(pending["approval_id"], pending["action_digest"])
        args["approval_id"] = pending["approval_id"]
    result = tool(server, "act", **args)["structuredContent"]
    assert result["ok"] and result["observation"]
    assert result["observation"]["observation_id"] != observed["observation_id"]
    assert result["application_success"] == "unverified"
    assert commands(d)[0]["op"] == "absolute"
    evidence = tool(server, "retrieve", query="Save")
    assert not evidence.get("isError", False) and "guide.txt" in str(evidence)


def test_mode_change_invalidates_old_coordinates_before_input():
    c, d = client()
    c.resume()
    ctx = context(c)
    d.status_response["video"].update(width=640, height=480)
    with pytest.raises(LocalKVMError):
        c.click(.5, .5, space="norm", **ctx)
    assert not commands(d)


def test_reconnect_after_reboot_succeeds_once_and_cannot_revive_old_observations():
    c, d = client()
    c.resume()
    old = context(c)
    d.status_response["boot_id"] = d.connect_response["boot_id"] = "c" * 32
    assert not c.resume()["agent"]["paused"]
    with pytest.raises(LocalKVMError):
        c.key("Enter", **old)
    assert c.key("Enter", **dict(context(c), request_id="after-reboot"))["ok"]


def test_pause_during_connect_cannot_be_cleared_by_late_response():
    c, d = client()
    original = d.request
    entered, unblock = threading.Event(), threading.Event()
    def interrupt(method, path, body=b""):
        response = original(method, path, body)
        if path == "/connect":
            entered.set()
            assert unblock.wait(3)
        return response
    d.request = interrupt
    errors = []
    def resume():
        try:
            c.resume()
        except LocalKVMError as exc:
            errors.append(exc)
    worker = threading.Thread(target=resume)
    worker.start()
    assert entered.wait(2)
    stopper = threading.Thread(target=c.pause)
    epoch = c._epoch
    stopper.start()
    # Pause must invalidate the local epoch before waiting for transport.
    for _ in range(1000):
        if c._epoch != epoch:
            break
        threading.Event().wait(.001)
    assert c._epoch != epoch
    unblock.set()
    worker.join(3)
    stopper.join(3)
    assert not worker.is_alive() and not stopper.is_alive() and errors
    assert c.status()["agent"]["paused"]
    assert c.bridge.cancelled.is_set() and not commands(d)


def test_cli_wireless_backend_reuses_compact_features_and_closes(monkeypatch):
    import sys
    from agent_kit import mcp_server
    from agent_kit.wireless_client import WirelessAgentClient
    c, d = client()
    constructed, served = [], []
    def factory(*args, **kwargs):
        constructed.append((args, kwargs))
        return c
    monkeypatch.setattr(WirelessAgentClient, "from_device", factory)
    monkeypatch.setattr(mcp_server, "LocalKVMClient", lambda **kw: pytest.fail("REST client must not be constructed"))
    monkeypatch.setattr(mcp_server, "serve", lambda server, *args: served.append(server))
    from agent_kit import action_safety
    monkeypatch.setattr(action_safety, "ApprovalStore", lambda *args: object())
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO()))
    result = mcp_server.main(["--backend", "wireless", "--url", "https://synthetic.invalid",
        "--token-file", "synthetic-token", "--ca-file", "synthetic-cert", "--keyboard-layout", "fr",
        "--approval-db", "synthetic-approvals", "--autonomy", "full",
        "--autonomy-stop-on-loop", "--autonomy-max-actions", "3"])
    assert result == 0 and isinstance(served[0], AgenticMcpServer)
    assert served[0]._autonomy == ("full", True, 3, None)
    assert constructed == [(("https://synthetic.invalid", "synthetic-token", "synthetic-cert"), {"layout": "fr"})]
    assert c._closed and not d.calls  # No implicit connect, capture or neutral release.


@pytest.mark.parametrize("args", [
    ["--backend", "wireless"],
    ["--ca-file", "synthetic"],
    ["--keyboard-layout", "fr"],
    ["--backend", "wireless", "--url", "https://synthetic.invalid", "--token-file", "x", "--ca-file", "y"],
    ["--backend", "wireless", "--url", "https://synthetic.invalid", "--token-file", "x", "--ca-file", "y", "--keyboard-layout", "fr", "--tool-surface", "granular"],
])
def test_invalid_wireless_cli_options_fail_before_runtime(monkeypatch, args):
    from agent_kit import mcp_server
    monkeypatch.setattr(mcp_server, "LocalKVMClient", lambda **kw: pytest.fail("No runtime access"))
    with pytest.raises(SystemExit) as error:
        mcp_server.main(args)
    assert error.value.code == 2


def test_fresh_capture_discards_frame_buffered_before_request():
    c, d = client()
    shot = c.screenshot()
    frames = [p for _, p, _ in d.calls if p.startswith("/frame")]
    assert len(frames) == 2
    assert "after=2" in frames[-1] and shot.source_seq == 3


@pytest.mark.parametrize("new_age", [1, 900])
def test_discarded_old_frame_does_not_prevent_requesting_newer_frame(new_age):
    c, d = client()
    request = d.request
    count = 0

    def aged_frames(method, path, body=b""):
        nonlocal count
        result, headers, data = request(method, path, body)
        if path.startswith("/frame?"):
            count += 1
            headers["x-frame-age-ms"] = str(900 if count == 1 else new_age)
        return result, headers, data

    d.request = aged_frames
    if new_age == 1:
        shot = c.screenshot()
        assert shot.freshness == "fresh" and shot.source_seq == 3
    else:
        with pytest.raises(LocalKVMError) as caught:
            c.screenshot()
        assert caught.value.body["capture_reason"] == "frame_stale"
    # One discarded frame, one candidate and, only after a stale download, one
    # error-only refetch; no unbounded retries.
    assert count == (2 if new_age == 1 else 3)
    assert not commands(d)


@pytest.mark.parametrize("format", ["png", "jpeg"])
def test_capture_uses_validated_jpeg_bytes_without_base64(monkeypatch, format):
    from types import SimpleNamespace
    from wireless_kvm import bridge
    c, d = client()
    def forbidden_encoding(*args, **kwargs):
        pytest.fail("Internal JPEG bytes must not be base64 encoded")
    monkeypatch.setattr(bridge, "base64", SimpleNamespace(b64encode=forbidden_encoding))
    shot = c.screenshot(format=format, max_width=80, roi=[40, 20, 160, 80])
    assert (shot.image_w, shot.image_h) == (80, 40)
    assert (shot.screen_w, shot.screen_h, shot.roi) == (320, 180, (40, 20, 160, 80))
    assert shot.mime == ("image/png" if format == "png" else "image/jpeg")
    image = Image.open(io.BytesIO(shot.data))
    assert image.size == (80, 40) and image.getpixel((20, 20)) == (255, 255, 255)
    assert shot.freshness == "fresh" and shot.source_seq == 3
    assert [path for _, path, _ in d.calls] == ["/status", "/frame?after=0&boot=", "/frame?after=2&boot=" + "b" * 32]


@pytest.mark.parametrize("failure", ["expired", "collision", "unsupported_text"])
def test_rejected_input_emits_no_reports(failure):
    c, d = client()
    c.resume()
    ctx = context(c)
    if failure == "collision":
        c.key("Enter", **ctx)
    elif failure == "expired":
        c._observations.ttl = -1
    before = len(commands(d))
    with pytest.raises(LocalKVMError):
        if failure == "unsupported_text":
            c.type_text("valid prefix" * 10 + "🙂", **ctx)
        else:
            c.key("Escape", **ctx)
    assert len(commands(d)) == before


def test_changed_image_cannot_execute_existing_approval(tmp_path):
    c, d = client()
    c.resume()
    store = ApprovalStore(tmp_path / "approval.sqlite3")
    server = AgenticMcpServer(c, approvals=store,
        perception=PerceptionEngine(detector=lambda _: [Detection("Save", (20, 20, 60, 40), .99)]))
    obs = tool(server, "observe")["structuredContent"]
    args = dict(action="click", observation_id=obs["observation_id"], mark_id=1)
    approval = tool(server, "act", **args)["structuredContent"]["approval"]
    store.approve(approval["approval_id"], approval["action_digest"])
    stream = io.BytesIO()
    Image.new("RGB", (320, 180), "black").save(stream, "JPEG")
    d.image = stream.getvalue()
    result = tool(server, "act", **args, approval_id=approval["approval_id"])
    assert result["isError"] and not commands(d)


def test_grounding_and_autonomy_limits_use_wireless_backend(tmp_path):
    from agent_kit.grounding_client import GroundingClient, GroundingConfig
    c, d = client()
    c.resume()
    grounding = GroundingClient(GroundingConfig(endpoint_url="http://localhost:8080/v1/chat/completions",
        model="synthetic-model"), transport=lambda *args: json.dumps({"choices": [
            {"finish_reason": "stop", "message": {"content": '{"point_2d":[400,400]}'}}]}).encode())
    server = AgenticMcpServer(c, approvals=ApprovalStore(tmp_path / "approval.sqlite3"),
        perception=PerceptionEngine(detector=lambda _: []), grounding=grounding,
        autonomy="full", autonomy_max_actions=1)
    obs = tool(server, "observe", find="gear")["structuredContent"]
    assert obs["marks"][0]["kind"] == "visual_point"
    result = tool(server, "act", action="click", observation_id=obs["observation_id"],
                  mark_id=obs["marks"][0]["id"])["structuredContent"]
    assert result["action"]["input_acknowledged"] and c.status()["agent"]["paused"]
    before = len(commands(d))
    tool(server, "control", command="resume")
    obs = tool(server, "observe", find="gear")["structuredContent"]
    result = tool(server, "act", action="click", observation_id=obs["observation_id"], mark_id=1)
    assert result["isError"] and len(commands(d)) == before


def test_repeated_no_progress_stops_wireless_input(tmp_path):
    c, d = client()
    c.resume()
    server = AgenticMcpServer(c, approvals=ApprovalStore(tmp_path / "approval.sqlite3"),
        perception=PerceptionEngine(detector=lambda _: [Detection("Save", (20, 20, 60, 40), .99)]),
        autonomy="full", autonomy_stop_on_loop=True)
    for _ in range(3):
        obs = tool(server, "observe")["structuredContent"]
        result = tool(server, "act", action="click", observation_id=obs["observation_id"], mark_id=1)
        assert result["structuredContent"]["action"]["input_acknowledged"]
    assert c.status()["agent"]["paused"]
    assert server._autonomy_loop_latched


def test_unified_client_over_real_synthetic_tls(tmp_path):
    from wireless_fixture import fake_device
    from agent_kit.wireless_client import WirelessAgentClient
    with fake_device(tmp_path) as (url, token, ca, state, _):
        c = WirelessAgentClient.from_device(url, token, ca, layout="fr")
        try:
            c.resume()
            ctx = context(c)
            result = c.type_text("a", **ctx)
            assert result["input_acknowledged"]
            assert state["reports"]
            assert c.screenshot().observation_id != ctx["observation_id"]
        finally:
            c.close()


def test_typing_obeys_one_deadline_on_slow_link(monkeypatch):
    import time
    c, d = client()
    c.resume()
    ctx = context(c)
    start = time.monotonic()
    now, sent_at = [start], []
    original = d.request
    def record(method, path, body=b""):
        if path == "/command":
            sent_at.append(now[0])
            now[0] += .06
        return original(method, path, body)
    def delay(seconds):
        now[0] += seconds
        return False
    d.request = record
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    monkeypatch.setattr(c.bridge.cancelled, "wait", delay)
    result = c.type_text("a" * 256, **ctx)
    assert not result["ok"] and not result["outcome_known"]
    assert sent_at and max(sent_at) - start < 30


def test_oversized_typing_rejected_before_any_input():
    c, d = client()
    c.resume()
    assert c.status()["limits"]["max_text_chars"] == 256
    with pytest.raises(LocalKVMError):
        c.type_text("a" * 257, **context(c))
    assert not commands(d)


def test_drag_checks_readiness_once_before_holding_button():
    c, d = client()
    c.resume()
    assert c.drag(.1, .1, .8, .8, **context(c))["ok"]
    press = next(i for i, (_, p, body) in enumerate(d.calls)
                 if p == "/command" and bytes.fromhex(json.loads(body)["report"])[8] & 1)
    assert all(path != "/status" for _, path, _ in d.calls[press:])


def test_slow_drag_never_claims_held_button_survived(monkeypatch):
    import time
    c, d = client()
    c.resume()
    ctx = context(c)
    now = [time.monotonic()]
    original = d.request
    def delayed(method, path, body=b""):
        result = original(method, path, body)
        if path == "/command" and bytes.fromhex(json.loads(body)["report"])[8] & 1:
            now[0] += 1.4
        return result
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    d.request = delayed
    result = c.drag(.1, .1, .8, .8, **ctx)
    assert not result["ok"] and not result["outcome_known"]
    assert len(commands(d)) == 2


def test_close_latches_closed_before_waiting_for_transport():
    c, d = client()
    c.resume()
    entered, finished = threading.Event(), threading.Event()
    original = c._stop_local
    def stopped(*args, **kwargs):
        result = original(*args, **kwargs)
        entered.set()
        return result
    c._stop_local = stopped
    with c._operation:
        closer = threading.Thread(target=lambda: (c.close(), finished.set()))
        closer.start()
        assert entered.wait(2)
        closed_while_waiting = c._closed
    closer.join(3)
    assert finished.is_set() and closed_while_waiting
    with pytest.raises(LocalKVMError):
        c.resume()


def test_status_geometry_uses_its_own_baseline_not_jpeg_dimensions():
    c, d = client()
    d.status_response["video"].update(width=640, height=480)
    c.resume()
    ctx = context(c)  # Decoded image is 320x180; status may describe another stage.
    assert c.key("Enter", **ctx)["ok"]
