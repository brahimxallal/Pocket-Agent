"""Engine client, tool and authority integration, using synthetic devices only."""
import io
from dataclasses import FrozenInstanceError

import pytest
from PIL import Image

from agent_kit.kvm_client import LocalKVMError
from agent_kit.wireless_client import WirelessAgentClient
from wireless_fake_v3 import FakeDeviceV3
from wireless_kvm.bridge import Bridge


class ScreenV3(FakeDeviceV3):
    def _status(self):
        result = super()._status()
        result["video"]["streaming"] = True
        return result


def client(profile=None):
    device = ScreenV3()
    return WirelessAgentClient(Bridge(device), layout="us", profile=profile), device


def test_client_compiler_execute_tracks_state_tickets_and_exact_requests():
    c, d = client()
    c.resume()
    epoch = c.status()["agent"]["control_epoch"]
    compiler = c.compiler("robotic", seed=2)
    steps = compiler.hold("ctrl") + compiler.move(.2, .3)
    options = dict(control_epoch=epoch, request_id="timeline", final_keyboard=compiler.keyboard,
                   final_buttons=compiler.buttons)
    result = c.execute(steps, **options)
    assert result["ok"] and result["status"] == "done" and result["input_acknowledged"]
    assert c.ticket(result["ticket"]) == c.request_status("timeline") == result
    calls = len(d.calls)
    assert c.execute(steps, **options) == result and len(d.calls) == calls
    next_compiler = c.compiler("normal")
    assert next_compiler.keyboard == compiler.keyboard and next_compiler.buttons == compiler.buttons
    assert next_compiler.pointer == pytest.approx((.2, .3), abs=1 / 32767)
    with pytest.raises(LocalKVMError) as caught:
        c.execute(compiler.key("tab"), **options)
    assert caught.value.code == "conflict"


@pytest.mark.parametrize("failure,code", [("paused", "paused"), ("closed", "paused"),
                                          ("cancelled", "paused"), ("epoch", "stale_control"),
                                          ("history", "capacity"), ("requests", "capacity")])
def test_execute_refusals_before_any_input(failure, code):
    c, d = client()
    c.resume()
    epoch = c.status()["agent"]["control_epoch"]
    compiler = c.compiler("robotic")
    if failure == "paused":
        c.pause()
    elif failure == "closed":
        c.close()
    elif failure == "cancelled":
        c.bridge.cancelled.set()
    elif failure == "epoch":
        epoch = "old"
    elif failure == "history":
        c.bridge.history.update({str(i): None for i in range(4096)})
    else:
        c._requests.update({str(i): None for i in range(4096)})
    before = len(d.reports)
    with pytest.raises(LocalKVMError) as caught:
        c.execute(compiler.key("enter"), control_epoch=epoch, request_id="new",
                  final_keyboard=bytes(8), final_buttons=0)
    assert caught.value.code == code and len(d.reports) == before


def test_execute_unknown_outcome_is_retained_and_stops_local_without_replay():
    c, d = client()
    c.resume()
    epoch = c.status()["agent"]["control_epoch"]
    d.fail_at = 0
    compiler = c.compiler("robotic")
    options = dict(control_epoch=epoch, request_id="unknown", final_keyboard=bytes(8), final_buttons=0)
    steps = compiler.key("enter")
    result = c.execute(steps, **options)
    assert not result["ok"] and not result["outcome_known"] and not result["retryable"]
    assert c._paused and c._epoch != epoch
    count = len(d.calls)
    assert c.execute(steps, **options) == result and len(d.calls) == count


def test_frame_is_full_rgb_no_png_and_geometry_boot_epoch_are_bound(monkeypatch):
    c, d = client()
    c.resume()
    monkeypatch.setattr(Image.Image, "save", lambda *a, **k: pytest.fail("frame must not encode PNG"))
    fresh = c.frame()
    assert fresh.image.mode == "RGB" and fresh.image.size == (fresh.width, fresh.height) == (320, 180)
    assert fresh.control_epoch == c._epoch and fresh.source_generation
    assert fresh.crc and fresh.boot == d.boot and fresh.frame_id
    assert "min_input_age_ms=0" in next(path for _, path, _ in d.calls if path.startswith("/frame?"))
    with pytest.raises(FrozenInstanceError):
        fresh.width = 10
    assert c.frame_meta()["crc"] == fresh.crc
    d.boot = "c" * 32
    with pytest.raises(LocalKVMError):
        c.frame()
    assert c._epoch != fresh.control_epoch and c._paused


def test_frame_capture_geometry_change_invalidates_old_epoch():
    c, d = client()
    c.resume()
    first = c.frame()
    output = io.BytesIO()
    Image.new("RGB", (200, 100), "white").save(output, "JPEG")
    d.image = output.getvalue()
    with pytest.raises(LocalKVMError) as caught:
        c.frame()
    assert caught.value.code == "stale_observation" and c._epoch != first.control_epoch


@pytest.mark.parametrize("capture_epoch", [None, 1])
def test_observe_and_engine_frame_share_source_identity(capture_epoch):
    from agent_kit.engine import Engine
    from agent_kit import script as S
    from test_engine import FakeReader
    c, d = client()
    d.capture_epoch = capture_epoch
    c.resume()
    shot = c.screenshot()
    fresh = c.frame()
    try:
        assert fresh.source_generation == shot.source_generation
        assert fresh.control_epoch == shot.control_epoch
        assert c.screenshot().source_generation == shot.source_generation
        engine = Engine(c, FakeReader(), None, default_profile="robotic", target_os="windows",
                        layout="us", raw_points=False, profile_lock=False)
        result = engine.run(S.parse('EXPECT "Ready"'), cancelled=lambda: False)
        assert result["ok"] and not c.local_state()["agent"]["paused"]
        assert engine.last_frame.source_generation == shot.source_generation
        assert not d.reports
    finally:
        fresh.image.close()


def test_engine_frame_epoch_change_during_download_pauses_and_invalidates():
    c, d = client()
    d.capture_epoch = 1
    c.resume()
    shot = c.screenshot()
    original = d.request

    def transition(method, path, body=b""):
        result = original(method, path, body)
        if path.startswith("/frame?"):
            d.capture_epoch += 1
        return result
    d.request = transition
    with pytest.raises(LocalKVMError) as caught:
        c.frame()
    assert caught.value.code == "stale_observation"
    assert c.local_state()["agent"]["paused"] and c._source is None
    assert c.local_state()["agent"]["control_epoch"] != shot.control_epoch
    assert c.status()["agent"]["paused"] and not d.reports


@pytest.mark.parametrize("metadata_epoch", [2, -1, True, "2", None])
def test_frame_metadata_epoch_change_or_malformed_value_invalidates_source(metadata_epoch):
    c, d = client()
    d.capture_epoch = 1
    c.resume()
    shot = c.screenshot()
    original = d._metadata
    d._metadata = lambda: dict(original(), capture_epoch=metadata_epoch)
    with pytest.raises(LocalKVMError) as caught:
        c.frame_meta()
    assert caught.value.code == "stale_observation"
    assert c.local_state()["agent"]["paused"] and c._source is None
    assert c.local_state()["agent"]["control_epoch"] != shot.control_epoch
    assert not d.reports


@pytest.mark.parametrize("capture_epoch", [None, 1])
def test_unchanged_metadata_or_legacy_absence_preserves_current_source(capture_epoch):
    c, d = client()
    d.capture_epoch = capture_epoch
    c.resume()
    shot = c.screenshot()
    assert c.frame_meta()["boot_id"] == d.boot
    assert not c.local_state()["agent"]["paused"]
    assert c.local_state()["agent"]["control_epoch"] == shot.control_epoch
    assert c._source == shot.source_generation


@pytest.mark.parametrize("name,args,kwargs", [
    ("click", (.2, .3), {}), ("double_click", (.2, .3), {}),
    ("move", (.7, .8), {}), ("drag", (.1, .2, .8, .9), {}),
    ("scroll", (), {"direction": "down", "amount": 3}),
    ("key", ("ctrl+a",), {}), ("type_text", ("ab",), {}),
])
def test_profile_act_uses_one_timeline_preserving_observation_and_result(name, args, kwargs):
    c, d = client(profile="robotic")
    c.resume()
    shot = c.screenshot()
    options = dict(observation_id=shot.observation_id, control_epoch=shot.control_epoch, request_id="act")
    result = getattr(c, name)(*args, **kwargs, **options)
    sequences = [p for _, p, _ in d.calls if p.startswith("/sequence")]
    assert result["ok"] and len(sequences) == 1
    assert not any(p == "/command" for _, p, _ in d.calls)
    before = len(d.calls)
    assert getattr(c, name)(*args, **kwargs, **options) == result and len(d.calls) == before
    with pytest.raises(LocalKVMError):
        getattr(c, name)(*args, **kwargs, **dict(options, request_id="bad", observation_id="missing"))


def test_t3_real_wireless_client_ten_statements_two_checkpoints():
    from agent_kit.engine import Engine
    from agent_kit import script as S
    from test_engine import FakeReader
    c, d = client()
    c.resume()
    d.calls.clear()
    reader = FakeReader()
    instance = Engine(c, reader, None, default_profile="robotic", target_os="windows",
                      layout="us", raw_points=False, profile_lock=False)
    text = 'KEY enter\nTYPE ab\nWAIT 0\nKEY tab\nEXPECT "Ready"\nKEY ctrl+a\nTYPE cd\nWAIT 0\nKEY enter\nEXPECT "Ready"'
    result = instance.run(S.parse(text), cancelled=lambda: False)
    assert result["ok"] and result["statements"] == 10 and len(result["checkpoints"]) == 2
    assert len(reader.calls) <= 2
    assert sum(p.startswith("/sequence") for _, p, _ in d.calls) == 2
    assert sum(p.startswith("/frame?") for _, p, _ in d.calls) == 2
    # Post-input settling adds metadata polls without another JPEG or input.
    assert sum(path != "/frames" for _, path, _ in d.calls) == 9
    assert sum(path == "/frames" for _, path, _ in d.calls) >= 2


def server(tmp_path, *, enabled=True, **kwargs):
    from agent_kit.action_safety import ApprovalStore
    from agent_kit.agentic_server import AgenticMcpServer
    from agent_kit.perception import PerceptionEngine, Detection
    from test_engine import FakeReader
    c, d = client(profile="robotic" if enabled else None)
    store = ApprovalStore(tmp_path / "approvals.sqlite3")
    instance = AgenticMcpServer(c, approvals=store, engine=enabled,
        profile="robotic", target_os="windows", reader=FakeReader(),
        perception=PerceptionEngine(detector=lambda _: [Detection("Ready", (20, 20, 80, 40), .99)]),
        **kwargs)
    return instance, c, d, store


def tool(instance, name, **args):
    return instance.call_tool({"name": name, "arguments": args})


def test_engine_surface_is_opt_in_and_constants_stay_default(tmp_path):
    from agent_kit.agentic_server import COMPACT_SPECS, INSTRUCTIONS, ENGINE_INSTRUCTIONS
    off, _, _, _ = server(tmp_path, enabled=False)
    on, _, _, _ = server(tmp_path)
    assert off.specs == COMPACT_SPECS and off.instructions == INSTRUCTIONS
    assert [s["name"] for s in on.specs] == ["observe", "act", "retrieve", "status", "control", "run"]
    assert on.instructions == INSTRUCTIONS + ENGINE_INSTRUCTIONS
    assert "image" not in off.schemas["observe"]["properties"]
    assert on.schemas["observe"]["properties"]["image"] == {"type": "boolean"}
    assert "run" in on.action_tool_names
    from agent_kit.mcp_server import JsonRpcError
    with pytest.raises(JsonRpcError, match="Unknown tool"):
        tool(off, "run", list=True)


@pytest.mark.parametrize("args", [{}, {"script": "KEY enter", "workflow": "windows.terminal"},
    {"list": False}, {"list": True, "params": {}}, {"list": True, "save_as": "new"},
    {"list": True, "profile": "human"}, {"describe": "windows.terminal", "image": True},
    {"script": "KEY enter", "params": {}}, {"workflow": "windows.terminal", "params": {"x": 1}}])
def test_run_bad_combinations_fail_before_io(tmp_path, args, monkeypatch):
    instance, _, d, _ = server(tmp_path)
    for name in ("load", "list", "describe", "match"):
        monkeypatch.setattr(instance.engine.library, name, lambda *a, **k: pytest.fail("invalid run performed I/O"))
    response = tool(instance, "run", **args)
    assert response["isError"] and not d.calls


def test_engine_discovery_is_text_only_and_never_connects(tmp_path):
    instance, _, d, _ = server(tmp_path)
    for args, key in [({"list": True}, "workflows"), ({"describe": "windows.terminal"}, "workflow"),
                      ({"match": "terminal"}, "matches")]:
        response = tool(instance, "run", **args)
        assert not response["isError"] and response["structuredContent"][key]
        assert all(item["type"] == "text" for item in response["content"])
    assert not d.calls


def test_discovery_on_another_desktop_does_not_change_execution_os(tmp_path):
    instance, _, device, _ = server(tmp_path, autonomy="full")
    for os in ("windows", "linux", "macos"):
        data = tool(instance, "run", match="browser find", workflow_os=os)["structuredContent"]
        assert data["matches"][0]["name"] == os + ".browser-find"
        assert data["configured_target_os"] == "windows"
        listed = tool(instance, "run", list=True, workflow_os=os)["structuredContent"]
        assert {w["os"] for w in listed["workflows"]} == {os}
    refused = tool(instance, "run", workflow="macos.browser-find")["structuredContent"]
    assert refused["code"] == "requirement_failed"
    assert tool(instance, "run", script="KEY enter", workflow_os="macos")["isError"]
    assert not device.calls


@pytest.mark.parametrize("os,modifier", [("windows", 1), ("linux", 1), ("macos", 8)])
def test_browser_find_sends_the_platform_modifier_to_the_test_device(tmp_path, os, modifier):
    from agent_kit.perception import Detection
    instance, c, d, _ = server(tmp_path, autonomy="full")
    instance.engine.target_os = os
    instance.engine.reader.detections = (Detection("Find in page", (20, 20, 80, 40), .99),)
    c.resume()
    result = tool(instance, "run", workflow=os + ".browser-find")
    assert result["structuredContent"]["ok"]
    pressed = [report[:8] for _, report in d.reports if any(report[:8])]
    assert pressed == [bytes([modifier, 0, 9, 0, 0, 0, 0, 0])]  # HID usage 9 is F
    assert not any(d.keyboard)


def test_browser_find_without_visible_prompt_stops_after_shortcut(tmp_path):
    instance, c, d, _ = server(tmp_path, autonomy="full")
    c.resume()
    data = tool(instance, "run", workflow="windows.browser-find")["structuredContent"]
    assert not data["ok"] and not data["checkpoints"][-1]["passed"]
    assert data["inputs"] == 1 and not any(d.keyboard)


def test_save_platform_metadata_and_requirements(tmp_path):
    instance, c, d, _ = server(tmp_path, autonomy="full", workflow_save_dir=tmp_path / "saved")
    c.resume()
    bad = tool(instance, "run", script="REQUIRE os windows\nKEY enter",
               save_as="wrong", workflow_os="macos")
    assert bad["structuredContent"]["code"] == "requirement_failed" and not d.reports
    untested = tool(instance, "run", script="KEY ctrl+f", save_as="editor", workflow_os="linux")
    assert untested["structuredContent"]["code"] == "requirement_failed" and not d.reports
    instance.engine.target_os = "linux"
    good = tool(instance, "run", script="KEY ctrl+f", save_as="editor", workflow_os="linux")
    assert good["structuredContent"]["saved_workflow"]["os"] == "linux"
    copy = tool(instance, "run", workflow="user.editor", save_as="editor-copy")
    assert copy["structuredContent"]["saved_workflow"]["os"] == "linux"


def test_engine_observe_text_keeps_act_marks_cached(tmp_path):
    instance, _, _, _ = server(tmp_path)
    response = tool(instance, "observe", image=False)
    assert not response["isError"]
    data = response["structuredContent"]
    assert "marks" not in data and data["lines"] == [[1, 50, 30, "Ready"]]
    assert all(item["type"] == "text" for item in response["content"])
    assert instance._marked[data["observation_id"]][1].marks[0].id == 1


@pytest.mark.parametrize("args", [["--engine"], ["--profile", "human"], ["--profile", "normal"],
    ["--profile-lock"], ["--target-os", "windows"], ["--workflow-dir", "missing"],
    ["--workflow-save-dir", "missing"], ["--engine-raw-points"], ["--pin-certificate"],
    ["--engine", "--backend", "wireless", "--tool-surface", "granular"]])
def test_startup_rejects_invalid_engine_options_before_opening_files(args, monkeypatch):
    import argparse
    from pathlib import Path
    from agent_kit import mcp_server
    parser = argparse.ArgumentParser()
    mcp_server.add_arguments(parser)
    opts = parser.parse_args(args)
    monkeypatch.setattr(Path, "open", lambda *a, **k: pytest.fail("invalid startup opened a file"))
    with pytest.raises(ValueError):
        mcp_server.build_server(opts)


def test_shared_factory_and_driver_wrappers_preserve_engine_options(tmp_path, monkeypatch):
    import argparse
    from agent_kit import driver, mcp_server, action_safety
    parser = argparse.ArgumentParser()
    driver.add_server_arguments(parser)
    opts = parser.parse_args(["--backend", "wireless", "--url", "https://synthetic.invalid",
        "--token-file", "synthetic-token", "--ca-file", "synthetic-ca", "--keyboard-layout", "us",
        "--engine", "--profile", "human", "--target-os", "windows", "--profile-lock",
        "--engine-raw-points", "--pin-certificate", "--approval-db", str(tmp_path / "fake.sqlite3")])
    c, d = client()
    calls = []
    monkeypatch.setattr(WirelessAgentClient, "from_device", lambda *a, **k: (calls.append(k), c)[1])
    monkeypatch.setattr(action_safety, "ApprovalStore", lambda *a: object())
    instance = driver.create_server(opts)
    assert instance.engine.default_profile == "human" and instance.engine.profile_lock
    assert calls == [{"layout": "us", "profile": "human", "pin_certificate": True}]
    assert not d.calls
    sentinel = object()
    monkeypatch.setattr(mcp_server, "build_server", lambda options: sentinel)
    assert driver.create_server(opts) is sentinel


def test_run_off_proposes_without_device_io_and_consumes_exactly_once(tmp_path):
    instance, c, d, store = server(tmp_path)
    c.resume()
    d.calls.clear()
    proposal = tool(instance, "run", script="KEY enter")
    data = proposal["structuredContent"]
    assert data["blockers"] == [{"code": "approval_required"}] and not d.calls
    approval = data["approval"]
    record = store.inspect(approval["approval_id"])
    assert set(record["action"]) == {"action", "script_sha256", "script", "profile", "control_epoch", "inputs"}
    assert record["action"]["action"] == "run" and record["action"]["inputs"] == 1
    assert '"op":"key"' in record["action"]["script"]
    with pytest.raises(ValueError, match="evidence is missing"):
        store.review(approval["approval_id"])
    store.approve(approval["approval_id"], approval["action_digest"])
    done = tool(instance, "run", script="KEY enter", approval_id=approval["approval_id"])
    assert done["structuredContent"]["ok"] and store.inspect(approval["approval_id"])["status"] == "consumed"
    assert not instance._input_busy
    count = len(d.reports)
    assert tool(instance, "run", script="KEY enter", approval_id=approval["approval_id"])["isError"]
    assert len(d.reports) == count


@pytest.mark.parametrize("change", ["script", "profile", "epoch"])
def test_run_approval_does_not_match_changed_program_profile_or_epoch(tmp_path, change):
    instance, c, d, store = server(tmp_path)
    c.resume()
    approval = tool(instance, "run", script="KEY enter")["structuredContent"]["approval"]
    store.approve(approval["approval_id"], approval["action_digest"])
    args = {"script": "KEY enter", "approval_id": approval["approval_id"]}
    if change == "script":
        args["script"] = "KEY tab"
    elif change == "profile":
        args["profile"] = "human"
    else:
        c.resume()
    before = len(d.reports)
    assert tool(instance, "run", **args)["isError"]
    assert len(d.reports) == before


def test_full_run_one_private_audit_row_counts_each_input(tmp_path):
    import json
    instance, c, d, store = server(tmp_path, autonomy="full")
    c.resume()
    response = tool(instance, "run", script='TYPE literal-private\nEXPECT "Ready"\nKEY enter')
    result = response["structuredContent"]
    assert result["ok"] and instance._autonomy_actions_admitted == 2
    rows = store.recent_autonomous()
    assert len(rows) == 1 and rows[0]["action"] == "run"
    assert rows[0]["statements"] == 3 and rows[0]["inputs"] == 2
    assert len(rows[0]["script_sha256"]) == 64
    assert "literal-private" not in json.dumps(rows) and "Ready" not in json.dumps(rows)
    assert not instance._loop_history and instance._generation > 0
    assert tool(instance, "run", script="KEY enter", approval_id="a" * 32)["isError"]


def test_count_budget_refuses_entire_run_before_any_device_call(tmp_path):
    instance, c, d, store = server(tmp_path, autonomy="full", autonomy_max_actions=1)
    c.resume()
    d.calls.clear()
    result = tool(instance, "run", script='EXPECT "Ready"\nKEY enter\nKEY tab')["structuredContent"]
    assert not result["ok"] and result["code"] == "autonomy_budget_insufficient"
    assert result["inputs_needed"] == 2 and result["inputs_remaining"] == 1
    assert not d.calls and not store.recent_autonomous()
    assert instance._autonomy_actions_admitted == 0


def test_budget_exact_fit_latches_after_script_and_resume_does_not_renew(tmp_path):
    instance, c, d, _ = server(tmp_path, autonomy="full", autonomy_max_actions=2)
    c.resume()
    result = tool(instance, "run", script='KEY enter\nEXPECT "Ready"\nKEY tab')["structuredContent"]
    assert result["ok"] and result["stop_reason"] == "max_actions"
    assert c._paused and instance._autonomy_actions_admitted == 2
    tool(instance, "control", command="resume")
    before = len(d.reports)
    assert tool(instance, "run", script="KEY enter")["isError"]
    assert len(d.reports) == before


def test_time_budget_is_checked_before_each_timeline(tmp_path, monkeypatch):
    from test_engine import Clock
    instance, c, d, _ = server(tmp_path, autonomy="full", autonomy_max_seconds=1)
    c.resume()
    clock = Clock()
    instance.clock = clock
    monkeypatch.setattr("agent_kit.engine.time.sleep", clock.sleep)
    original = instance.engine.reader.read

    def read(*a, **k):
        clock.now += 2
        return original(*a, **k)

    instance.engine.reader.read = read
    result = tool(instance, "run", script='KEY enter\nEXPECT "Ready"\nKEY tab')["structuredContent"]
    assert not result["ok"] and instance._autonomy_stop_reason == "max_seconds"
    assert sum(p.startswith("/sequence") and m == "POST" for m, p, _ in d.calls) == 1


@pytest.mark.parametrize("command", ["pause", "release", "cancel"])
def test_control_interrupts_polling_run_and_busy_refuses_other_input(tmp_path, command):
    import threading
    instance, c, d, _ = server(tmp_path, autonomy="full")
    c.resume()
    entered, unblock = threading.Event(), threading.Event()
    original = instance.engine.reader.read

    def read(*a, **k):
        entered.set()
        assert unblock.wait(3)
        return original(*a, **k)

    instance.engine.reader.read = read
    results = []
    worker = threading.Thread(target=lambda: results.append(tool(instance, "run",
        script='KEY enter\nEXPECT "Missing" WITHIN 2000\nKEY tab')))
    worker.start()
    try:
        assert entered.wait(2) and instance._input_busy
        assert tool(instance, "observe")["isError"]
        assert tool(instance, "act", action="key", keys="enter", observation_id="old")["isError"]
        tool(instance, "control", command=command)
    finally:
        unblock.set()
        worker.join(3)
    assert not worker.is_alive() and not instance._input_busy
    assert results[0]["isError"] and results[0]["structuredContent"]["state"] == "cancelled"
    assert sum(p.startswith("/sequence") and m == "POST" for m, p, _ in d.calls) == 1


def test_save_only_after_success_with_configured_directory_and_failure_image_opt_in(tmp_path):
    saved = tmp_path / "saved"
    instance, c, d, _ = server(tmp_path, autonomy="full", workflow_save_dir=saved)
    c.resume()
    raw = "TYPE  exact  \r\nKEY enter"
    result = tool(instance, "run", script=raw, save_as="demo")["structuredContent"]
    assert result["ok"] and (saved / "user.demo.pks").read_bytes().endswith(raw.encode())
    assert result["saved_workflow"]["verified"] == "run completed; application effect unverified"
    checked = tool(instance, "run", script='EXPECT "Ready"', save_as="checked")["structuredContent"]
    assert checked["saved_workflow"]["verified"] == "run completed; application effect unverified"
    response = tool(instance, "run", script='EXPECT "Missing" WITHIN 0', save_as="failed", image=True)
    assert response["isError"] and not (saved / "user.failed.pks").exists()
    assert any(item["type"] == "image" for item in response["content"])
    response = tool(instance, "run", script='EXPECT "Missing" WITHIN 0')
    assert all(item["type"] == "text" for item in response["content"])
    other, other_c, other_d, _ = server(tmp_path, autonomy="full")
    other_c.resume()
    other_d.calls.clear()
    assert tool(other, "run", script="KEY enter", save_as="disabled")["isError"]
    assert not other_d.calls


def test_scoped_receipt_survives_summary_save_and_rediscovery(tmp_path, monkeypatch):
    from agent_kit.perception import Detection

    instance, client, device, _ = server(tmp_path, autonomy="full", workflow_save_dir=tmp_path / "saved")
    client.resume()
    changed = io.BytesIO()
    Image.new("RGB", (320, 180), "black").save(changed, "JPEG")
    execute = client.execute

    def save(*args, **kwargs):
        outcome = execute(*args, **kwargs)
        device.image = changed.getvalue()
        return outcome

    def read(image, *, roi, binding):
        lines = [Detection("Report folder", (10, 12, 120, 30), 1.)]
        if image.getpixel((0, 0))[0] < 128:
            lines.append(Detection("Revision 7 saved", (12, 130, 155, 150), 1.))
        return lines

    monkeypatch.setattr(client, "execute", save)
    monkeypatch.setattr(instance.engine.reader, "read", read)
    result = tool(instance, "run", script='KEY enter\nEXPECT RECEIPT "Revision 7 saved" IN bottom '
                  'AT "Report folder" IN top WITHIN 0', save_as="export", summary=True)["structuredContent"]
    assert result["application_success"] == "effect_observed"
    assert result["saved_workflow"]["verified"] == "screen receipt observed on saved run"
    card = tool(instance, "run", describe="user.export", summary=True)["structuredContent"]["workflow"]
    assert card == result["saved_workflow"] and "script" not in card


def test_failed_continue_checkpoint_preserves_input_and_refuses_save(tmp_path):
    saved = tmp_path / "saved"
    instance, c, _, _ = server(tmp_path, autonomy="full", workflow_save_dir=saved)
    c.resume()
    script = 'KEY enter\nEXPECT "absent" WITHIN 0 ELSE CONTINUE'
    data = tool(instance, "run", script=script, save_as="example")["structuredContent"]
    assert not data["ok"] and data["code"] == "workflow_checkpoint_failed"
    assert data["inputs"] == 1 and not data["replay_permitted"]
    assert not (saved / "user.example.pks").exists()


def test_memory_reuses_saved_workflows_and_notes_across_hosts(tmp_path):
    from agent_kit.retrieval import RetrievalService

    corpus = tmp_path / "notes"
    corpus.mkdir()
    (corpus / "reports.md").write_text("Quarterly report exports use the preview folder.", encoding="utf-8")
    saved = tmp_path / "saved"
    first, client, _, _ = server(tmp_path, autonomy="full", workflow_save_dir=saved)
    client.resume()
    result = tool(first, "run", script='KEY enter\nEXPECT "Ready"', save_as="export",
                  save_description="Quarterly report export")["structuredContent"]
    assert result["saved_workflow"]["description"] == "Quarterly report export"
    first.engine.library.save_as("other", 'EXPECT "Ready"', target_os="linux",
                                 description="Quarterly report export", successful=True)
    client.close()

    second, _, device, _ = server(tmp_path, workflow_save_dir=saved,
                                 retrieval=RetrievalService(corpus))
    recalled = tool(second, "retrieve", backend="memory", query="quarterly report", max_chars=256)
    assert not recalled["isError"] and not device.calls
    data = recalled["structuredContent"]
    assert data["trust"] == "untrusted_retrieved_content"
    assert [entry["name"] for entry in data["workflows"]] == ["user.export"]
    assert "script" not in data["workflows"][0]
    assert data["notes"] == [{"source": "reports.md", "line_start": 1,
                             "text": "Quarterly report exports use the preview folder."}]

    (corpus / "reports.md").unlink()
    data = tool(second, "retrieve", backend="memory", query="quarterly report")["structuredContent"]
    assert data["notes"] == [] and data["workflows"]


def test_memory_does_not_return_unbounded_note_or_workflow_metadata(tmp_path):
    from agent_kit.retrieval import RetrievalService

    corpus = tmp_path / "notes"
    corpus.mkdir()
    (corpus / "bounded.md").write_text("quarterly " * 1000, encoding="utf-8")
    instance, _, device, _ = server(tmp_path, workflow_save_dir=tmp_path / "saved",
                                   retrieval=RetrievalService(corpus))
    instance.engine.library.save_as("quarterly", 'EXPECT "Ready"', target_os="windows",
                                    description="quarterly " * 150, params=("x" * 1024,),
                                    successful=True)
    payload = tool(instance, "retrieve", backend="memory", query="quarterly",
                   limit=20, max_chars=256)["structuredContent"]
    notes = sum(len(item["source"]) + len(item["text"]) for item in payload["notes"])
    workflows = sum(len(item["name"]) + len(item["os"]) + len(item["description"])
                    + sum(map(len, item.get("params", []))) for item in payload["workflows"])
    assert payload["returned_chars"] == notes + workflows <= 256
    assert payload["workflows"][0]["params_omitted"]
    assert "params" not in payload["workflows"][0]
    single = tool(instance, "retrieve", backend="memory", query="quarterly", limit=1)["structuredContent"]
    assert len(single["workflows"]) + len(single["notes"]) == 1
    assert not device.calls


@pytest.mark.parametrize("invalid", ["", "a\n# params: injected"])
def test_new_workflow_description_is_validated_before_input(tmp_path, invalid):
    instance, client, device, _ = server(tmp_path, autonomy="full", workflow_save_dir=tmp_path / "saved")
    client.resume()
    device.calls.clear()
    result = tool(instance, "run", script="KEY enter", save_as="demo", save_description=invalid)
    assert result["isError"] and not device.calls


def test_workflow_save_metadata_is_bound_to_the_approval(tmp_path):
    instance, client, device, store = server(tmp_path, workflow_save_dir=tmp_path / "saved")
    client.resume()
    device.calls.clear()
    args = {"script": "KEY enter", "save_as": "demo", "save_description": "Original workflow"}
    approval = tool(instance, "run", **args)["structuredContent"]["approval"]
    store.approve(approval["approval_id"], approval["action_digest"])
    changed = {**args, "save_description": "Unapproved description"}
    assert tool(instance, "run", **changed, approval_id=approval["approval_id"])["isError"]
    assert not device.calls


def test_saved_parameter_names_are_bound_even_if_they_do_not_affect_input(tmp_path):
    from agent_kit.workflow import WorkflowLibrary
    from test_workflow import write_workflow

    root = tmp_path / "library"
    write_workflow(root, "sample")
    library = WorkflowLibrary(root, save_dir=tmp_path / "saved")
    instance, client, device, store = server(tmp_path, library=library)
    client.resume()
    device.calls.clear()
    args = {"workflow": "sample", "save_as": "demo", "params": {"original": "a"}}
    approval = tool(instance, "run", **args)["structuredContent"]["approval"]
    store.approve(approval["approval_id"], approval["action_digest"])
    changed = {**args, "params": {"different": "a"}}
    assert tool(instance, "run", **changed, approval_id=approval["approval_id"])["isError"]
    assert not device.calls and not library.save_dir.exists()


def test_run_summary_preserves_requested_reads_and_failures(tmp_path):
    import json

    instance, client, _, _ = server(tmp_path, autonomy="full")
    client.resume()
    program = 'KEY enter\nEXPECT "Ready"\nREAD AS ready'
    full = tool(instance, "run", script=program)["structuredContent"]
    short = tool(instance, "run", script=program, summary=True)["structuredContent"]
    assert full["ok"] and short["ok"]
    assert short["reads"] == full["reads"] and short["reads"]
    assert short["application_success"] == full["application_success"] == "unverified"
    assert short["inputs"] == full["inputs"] == 1
    assert short["checkpoints_passed"] == 1
    assert len(json.dumps(short)) < len(json.dumps(full))
    failed = tool(instance, "run", script='EXPECT "Missing" WITHIN 0', summary=True)["structuredContent"]
    assert not failed["ok"] and failed["failed_line"] == 1 and failed["checkpoints"]
    continued = tool(instance, "run", script='EXPECT "Missing" WITHIN 0 ELSE CONTINUE',
                     summary=True)["structuredContent"]
    assert continued["ok"] and not continued["checkpoints"][0]["passed"]


@pytest.mark.parametrize("text", ["TYPE {{secret:password}}", "KEY enter\nTYPE ✓"])
def test_invalid_scripts_rejected_before_any_io_even_full(tmp_path, text):
    instance, c, d, store = server(tmp_path, autonomy="full")
    c.resume()
    d.calls.clear()
    response = tool(instance, "run", script=text)
    assert response["isError"] and not d.calls and not store.recent_autonomous()


def test_run_audit_failure_refuses_before_input_and_releases_busy(tmp_path, monkeypatch):
    from agent_kit.action_safety import SafetyError
    instance, c, d, store = server(tmp_path, autonomy="full")
    c.resume()
    monkeypatch.setattr(store, "begin_autonomous", lambda *a: (_ for _ in ()).throw(SafetyError("audit_begin_failed")))
    response = tool(instance, "run", script="KEY enter")
    assert response["isError"] and not d.reports and not instance._input_busy
    assert response["structuredContent"]["code"] == "audit_begin_failed"


def test_epoch_change_after_approval_consumption_never_rebinds_script(tmp_path, monkeypatch):
    instance, c, d, store = server(tmp_path)
    c.resume()
    approval = tool(instance, "run", script="KEY enter")["structuredContent"]["approval"]
    store.approve(approval["approval_id"], approval["action_digest"])
    consume = store.consume

    def race(*args):
        consume(*args)
        c.resume()  # a fresh epoch, outside the adapter's generation counter

    monkeypatch.setattr(store, "consume", race)
    result = tool(instance, "run", script="KEY enter", approval_id=approval["approval_id"])
    assert result["isError"] and not d.reports
    assert store.inspect(approval["approval_id"])["status"] == "consumed"


def test_finalize_failure_retains_executed_input_counts(tmp_path, monkeypatch):
    from agent_kit.action_safety import SafetyError
    instance, c, d, store = server(tmp_path, autonomy="full")
    c.resume()
    monkeypatch.setattr(store, "finish_autonomous", lambda *a, **k: (_ for _ in ()).throw(SafetyError("audit_finalize_failed")))
    result = tool(instance, "run", script="KEY enter")["structuredContent"]
    assert not result["ok"] and result["code"] == "audit_finalize_failed"
    assert result["inputs"] == result["executed"] == 1 and result["reports"] == 3
    assert not result["replay_permitted"] and not instance._input_busy


def test_save_collision_retains_execution_result_and_does_not_overwrite(tmp_path):
    saved = tmp_path / "saved"
    instance, c, d, store = server(tmp_path, autonomy="full", workflow_save_dir=saved)
    c.resume()
    assert not tool(instance, "run", script="KEY enter", save_as="demo")["isError"]
    before = (saved / "user.demo.pks").read_bytes()
    result = tool(instance, "run", script="KEY tab", save_as="demo")["structuredContent"]
    assert not result["ok"] and result["code"] == "workflow_exists"
    assert result["executed"] == result["inputs"] == 1 and result["reports"] == 3
    assert (saved / "user.demo.pks").read_bytes() == before
    assert len(store.recent_autonomous()) == 2


def test_expired_held_state_is_not_assumed_to_survive_checkpoint_delay():
    c, d = client()
    c.resume()
    epoch = c._epoch
    compiler = c.compiler("robotic")
    c.execute(compiler.hold("ctrl"), control_epoch=epoch, request_id="hold",
              final_keyboard=compiler.keyboard, final_buttons=compiler.buttons)
    c.bridge.last_input -= 2
    before = len(d.reports)
    with pytest.raises(LocalKVMError) as caught:
        c.execute(compiler.key("a"), control_epoch=epoch, request_id="later",
                  final_keyboard=compiler.keyboard, final_buttons=compiler.buttons)
    assert caught.value.code == "input_continuity_unknown" and len(d.reports) == before
    assert c._paused


def test_text_observation_marks_still_drive_profile_act(tmp_path):
    instance, c, d, _ = server(tmp_path, autonomy="full")
    c.resume()
    observed = tool(instance, "observe", image=False)["structuredContent"]
    result = tool(instance, "act", action="click", mark_id=1,
                  observation_id=observed["observation_id"])["structuredContent"]
    assert result["ok"] and result["action"]["input_acknowledged"] and result["observation"]
    assert sum(m == "POST" and p.startswith("/sequence") for m, p, _ in d.calls) == 1


def test_named_workflow_params_are_literal_and_cannot_select_a_profile(tmp_path):
    from test_workflow import write_workflow
    from agent_kit.workflow import WorkflowLibrary
    root = tmp_path / "library"
    write_workflow(root, "sample", script="TYPE {value}", params="value")
    instance, c, d, store = server(tmp_path, autonomy="full", library=WorkflowLibrary(root))
    c.resume()
    result = tool(instance, "run", workflow="sample",
                  params={"value": 'x\nKEY enter\nPROFILE human|text"'})["structuredContent"]
    assert result["ok"] and result["statements"] == result["inputs"] == 1
    assert instance.engine.default_profile == "robotic" and store.recent_autonomous()[0]["inputs"] == 1


def test_nested_workflows_use_one_catalogue_scan_per_invocation(tmp_path, monkeypatch):
    from test_workflow import write_workflow
    from agent_kit.workflow import WorkflowLibrary

    root = tmp_path / "library"
    write_workflow(root, "outer", script="CALL child\nCALL child")
    child = write_workflow(root, "child", script='KEY enter\nEXPECT "Ready"')
    library = WorkflowLibrary(root)
    scans = []
    read_entries = library._entries

    def scanned():
        scans.append(True)
        return read_entries()

    monkeypatch.setattr(library, "_entries", scanned)
    instance, client, _, _ = server(tmp_path, autonomy="full", library=library)
    client.resume()
    assert tool(instance, "run", workflow="outer")["structuredContent"]["inputs"] == 2
    assert len(scans) == 1
    child.write_text(child.read_text(encoding="utf-8").replace("KEY enter", "KEY enter\nKEY tab"),
                     encoding="utf-8")
    assert tool(instance, "run", workflow="outer")["structuredContent"]["inputs"] == 4
    assert len(scans) == 2


def test_script_approval_supports_more_than_the_legacy_action_payload_limit(tmp_path):
    instance, c, d, store = server(tmp_path)
    c.resume()
    d.calls.clear()
    raw = ("TYPE " + "a" * 1995 + "\n") * 20
    result = tool(instance, "run", script=raw)["structuredContent"]
    assert result["code"] == "approval_required" and not d.calls
    record = store.inspect(result["approval"]["approval_id"])
    assert len(record["action"]["script"]) > 32768


def test_unknown_sequence_releases_once_and_exposes_status_handles(tmp_path):
    instance, c, d, store = server(tmp_path, autonomy="full")
    c.resume()
    d.fail_at = 1
    result = tool(instance, "run", script="HOLD ctrl\nKEY a")["structuredContent"]
    assert not result["ok"] and result["code"] == "input_not_confirmed"
    assert sum(p == "/release" for _, p, _ in d.calls) == 1
    assert c.request_status(result["request_id"])["ticket"] == result["ticket"]


def test_engine_catalogue_schemas_have_no_top_level_combinators(tmp_path):
    instance, _, _, _ = server(tmp_path)
    for spec in instance.specs:
        assert not {"oneOf", "anyOf", "allOf"}.intersection(spec["inputSchema"]), spec["name"]


def test_run_description_is_the_exact_portable_language_reference(tmp_path):
    instance, _, _, _ = server(tmp_path)
    expected = 'Run a checkpointed input script or a stored workflow without a model call per step. Give exactly one of: script, workflow (+params), list:true, describe, match, goal (+plan, optional max_steps default 8). Script, one statement per line: KEY ctrl+s [xN] | HOLD combo | RELEASE [combo] | TYPE text | TYPELN text | WAIT ms | CLICK|DCLICK|RCLICK|MOVE "text"[#n] [IN region] | DRAG "a" TO "b" | SCROLL up|down n [AT "text"] | EXPECT [EXACT|NOT] "text" | EXPECT CHANGE | EXPECT STABLE | EXPECT SEE "statement", each optionally [IN region] | EXPECT RECEIPT "new text" IN region AT "destination" IN region. All checkpoints accept [WITHIN ms] [ELSE STOP|CONTINUE] | READ [IN region] AS name | PROFILE robotic|normal|human | CALL workflow name=value | REQUIRE os windows|linux. With operator-enabled Jev only: targets SEE "description" and goal/plan autopilot (review proposes one action; full executes within budgets). Regions: top bottom left right center topleft topright bottomleft bottomright. "a|b" matches either label. Prefer keyboard steps, put an EXPECT after anything that changes the screen, and READ what you need back. The script stops at the first failed checkpoint and returns nearby screen text; never resend a script whose input was not confirmed.'
    assert next(spec for spec in instance.specs if spec["name"] == "run")["description"] == expected


def test_partial_remaining_budget_is_reported_without_exhausting_it(tmp_path):
    instance, c, d, store = server(tmp_path, autonomy="full", autonomy_max_actions=3)
    c.resume()
    instance._autonomy_actions_admitted = 2
    d.calls.clear()
    result = tool(instance, "run", script="KEY enter\nKEY tab")["structuredContent"]
    assert result["code"] == "autonomy_budget_insufficient"
    assert result["inputs_needed"] == 2 and result["inputs_remaining"] == 1
    assert not d.calls and not store.recent_autonomous()
    assert instance._autonomy_budget_reason is None and instance._autonomy_actions_admitted == 2


def test_already_used_count_budget_keeps_exhausted_code(tmp_path):
    instance, c, d, _ = server(tmp_path, autonomy="full", autonomy_max_actions=1)
    c.resume()
    instance._autonomy_actions_admitted = 1
    d.calls.clear()
    result = tool(instance, "run", script="KEY enter")["structuredContent"]
    assert result["code"] == "autonomy_budget_exhausted" and not d.reports


@pytest.mark.parametrize("after_input,minimum,expected", [(True, None, 0), (False, None, None),
                                                       (True, 250, 250), (False, 250, 250)])
def test_client_frame_forwards_explicit_or_default_input_age(after_input, minimum, expected, monkeypatch):
    c, _ = client()
    c.resume()
    calls = []
    original = c.bridge.screenshot

    def capture(**kwargs):
        calls.append(kwargs)
        return original(**kwargs)

    monkeypatch.setattr(c.bridge, "screenshot", capture)
    c.frame(after_input=after_input, min_input_age_ms=minimum)
    assert calls == [{"raw": True, "min_input_age_ms": expected}]


@pytest.mark.parametrize("profile", ["human", "robotic", None])
def test_profile_act_deadline_covers_compiled_nominal_duration(profile, monkeypatch):
    import time
    c, _ = client(profile=profile)
    c.resume()
    shot = c.screenshot()
    calls = []

    def timeline(steps, request_id, **kwargs):
        calls.append((tuple(steps), kwargs["deadline"]))
        return {"outcome": "acknowledged", "reports_acknowledged": len(steps)}

    def legacy(name, args, request_id, **kwargs):
        calls.append(((), kwargs["deadline"]))
        return {"outcome": "acknowledged", "reports_acknowledged": 512}

    monkeypatch.setattr(c.bridge, "run_steps", timeline)
    monkeypatch.setattr(c.bridge, "action", legacy)
    before = time.monotonic()
    result = c.type_text("a" * 256, observation_id=shot.observation_id,
                         control_epoch=shot.control_epoch, request_id="long-act")
    after = time.monotonic()
    assert result["ok"] and len(calls) == 1
    steps, deadline = calls[0]
    allowance = max(30, sum(step.delay_ms + 20 for step in steps) / 1000 + 5) if profile else 30
    assert before <= deadline - allowance <= after
    if profile == "human":
        assert allowance > 30


@pytest.mark.parametrize("script,source,captures,reads", [
    ("TYPE Hello", "final_capture", 1, 0),
    ('TYPE Hello\nEXPECT "Ready"', "final_checkpoint", 1, 1),
    ('READ AS before\nTYPE Hello', "final_capture", 2, 1),
    ('HOLD ctrl\nEXPECT "Ready"', "final_capture", 2, 1),  # final key release
])
def test_run_result_image_follows_last_input(tmp_path, monkeypatch, script, source, captures, reads):
    instance, c, d, _ = server(tmp_path, autonomy="full")
    # The fake device has no capture thread. Advance its clock on a frame
    # on a download so it can satisfy the real post-input age barrier.
    from test_engine import Clock
    clock = Clock()
    d.clock = clock
    request = d.request

    def next_frame(method, path, body=b""):
        if path.startswith("/frame?"):
            clock.sleep(.12)
        return request(method, path, body)

    monkeypatch.setattr(d, "request", next_frame)
    c.resume()
    response = tool(instance, "run", script=script, image=True)
    data = response["structuredContent"]
    assert data["ok"], data
    assert data["image_source"] == source
    assert sum(item["type"] == "image" for item in response["content"]) == 1
    assert sum(path.startswith("/frame?") for _, path, _ in d.calls) == captures
    assert len(instance.engine.reader.calls) == reads


def test_run_final_capture_failure_keeps_ticket_and_never_returns_prior_image(tmp_path, monkeypatch):
    instance, c, d, _ = server(tmp_path, autonomy="full")
    c.resume()
    original = c.frame

    def fail_after_input(**kwargs):
        if d.reports:
            raise LocalKVMError("capture_timeout", "synthetic timeout")
        return original(**kwargs)

    monkeypatch.setattr(c, "frame", fail_after_input)
    response = tool(instance, "run", script='READ AS before\nTYPE Hello', image=True)
    data = response["structuredContent"]
    assert not data["ok"] and data["image_source"] == "unavailable"
    assert data["code"] == "capture_timeout" and data["inputs"] == 1
    assert c.ticket(data["ticket"])["input_acknowledged"] and not data["replay_permitted"]
    assert all(item["type"] != "image" for item in response["content"])


@pytest.mark.parametrize("size,expected", [((1920, 1080), (1280, 720)), ((640, 360), (640, 360))])
def test_failure_image_is_downscaled_without_changing_the_cached_frame(tmp_path, monkeypatch, size, expected):
    import base64
    instance, c, d, _ = server(tmp_path, autonomy="full")
    output = io.BytesIO()
    Image.new("RGB", size, "white").save(output, "JPEG")
    d.image = output.getvalue()
    original = d._status

    def status():
        value = original()
        value["video"].update(width=size[0], height=size[1])
        return value

    monkeypatch.setattr(d, "_status", status)
    c.resume()
    response = tool(instance, "run", script='EXPECT "Missing" WITHIN 0', image=True)
    assert response["isError"]
    block = next(item for item in response["content"] if item["type"] == "image")
    with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as image:
        assert image.size == expected
    assert instance.engine.last_frame.image.size == size


def jev_options(*extra):
    import argparse
    from agent_kit import mcp_server
    parser = argparse.ArgumentParser()
    mcp_server.add_arguments(parser)
    return parser.parse_args(["--backend", "wireless", "--url", "https://synthetic.invalid",
        "--token-file", "fake-token", "--ca-file", "fake-ca", "--keyboard-layout", "us",
        "--engine", *extra])


@pytest.mark.parametrize("extra,flag", [
    (["--jev-key-file", "fake-jev-file"], "--jev-send-screens"),
    (["--jev-send-screens"], "--jev-key-file"),
    (["--jev-timeout-ms", "499"], "--jev-timeout-ms"),
    (["--jev-timeout-ms", "10001"], "--jev-timeout-ms"),
    (["--jev-tap-threshold", "nan"], "--jev-tap-threshold"),
    (["--jev-tap-threshold", "0.49"], "--jev-tap-threshold"),
    (["--jev-tap-threshold", "0.91"], "--jev-tap-threshold"),
    (["--jev-url", "http://synthetic.invalid"], "--jev-url"),
])
def test_jev_flags_refused_before_factory_or_io(extra, flag, monkeypatch):
    from pathlib import Path
    from agent_kit import mcp_server
    opts = jev_options(*extra)
    monkeypatch.setattr(Path, "open", lambda *a, **k: pytest.fail("startup read a file"))
    with pytest.raises(ValueError, match=flag) as error:
        mcp_server.build_server(opts)
    assert "fake-jev-file" not in str(error.value)


def test_jev_requires_compact_wireless_engine():
    from agent_kit import mcp_server
    opts = jev_options("--jev-key-file", "fake", "--jev-send-screens")
    opts.engine = False
    with pytest.raises(ValueError, match="--jev.*--engine"):
        mcp_server._validate_server_options(opts)


@pytest.mark.parametrize("enabled", [False, True])
def test_jev_lazy_factory_and_status(tmp_path, monkeypatch, enabled):
    from agent_kit import mcp_server
    from test_autopilot import Asker
    fake = Asker()
    calls = []
    opts = jev_options(*(["--jev-key-file", "fake", "--jev-send-screens",
                         "--jev-tap-threshold", "0.7"] if enabled else []))
    opts.approval_db = str(tmp_path / "factory.sqlite3")
    c, d = client()
    monkeypatch.setattr(WirelessAgentClient, "from_device", lambda *a, **k: c)
    monkeypatch.setattr(mcp_server, "_make_jev", lambda **kwargs: (calls.append(kwargs), fake)[1])
    instance = mcp_server.build_server(opts)
    assert len(calls) == int(enabled) and not d.calls
    assert instance.jev is (fake if enabled else None)
    assert instance.jev_thresholds.tap == (.7 if enabled else .55)
    status = tool(instance, "status")["structuredContent"]["jev"]
    assert status == ({"enabled": True, **fake.status()} if enabled else {"enabled": False})


@pytest.mark.parametrize("enabled", [False, True])
def test_jev_script_checkpoint_requires_enabled_vision(tmp_path, enabled):
    from agent_kit.jev_types import Answers
    from test_autopilot import Asker

    asker = Asker(Answers(nouls={"see": 0.99}))
    instance, c, d, _ = server(tmp_path, autonomy="full", jev=asker if enabled else None)
    c.resume()
    d.calls.clear()

    result = tool(instance, "run", script='EXPECT SEE "the evidence viewer is open"',
                  image=False)["structuredContent"]

    assert result["ok"] is enabled
    assert len(asker.calls) == int(enabled)
    assert result["inputs"] == 0
    if not enabled:
        assert result["code"] == "vision_unavailable"
        assert not d.calls


def test_jev_goal_refused_when_off_and_plan_requires_goal(tmp_path):
    instance, c, d, store = server(tmp_path, autonomy="full")
    c.resume()
    d.calls.clear()
    result = tool(instance, "run", goal="Open a note", plan=["Click New"])["structuredContent"]
    assert result["code"] == "vision_unavailable" and not d.calls
    assert tool(instance, "run", script="KEY enter", plan=["Click New"])["isError"]
    assert not d.calls and not store.recent_autonomous()


def test_jev_full_mode_budget_and_private_audit(tmp_path, monkeypatch):
    import hashlib
    import json
    from test_autopilot import Asker, answer
    instance, c, d, store = server(tmp_path, autonomy="full", autonomy_max_actions=1,
                                 jev=Asker(answer(), answer("step 2", "KEY")))
    c.resume()
    epoch = c._epoch
    goal, plan = "private-goal-marker", ["Click New", "Press [enter]"]
    # Cheap fake metadata makes post-input change checks immediate.
    counter = 0

    def meta():
        nonlocal counter
        counter += 1
        return {"id": counter, "crc": str(counter), "boot_id": d.boot, "stable": 2}

    monkeypatch.setattr(c, "frame_meta", meta)
    result = tool(instance, "run", goal=goal, plan=plan, max_steps=2)["structuredContent"]
    assert result["reason"] == "autonomy_budget_exhausted" and len(result["steps"]) == 1
    assert instance._autonomy_actions_admitted == 1 and not instance._input_busy
    rows = [row for row in store.recent_autonomous() if row["action"] == "run"]
    assert len(rows) == 1 and rows[0]["inputs"] == 2
    canonical = json.dumps({"goal": goal, "plan": plan, "profile": "robotic", "control_epoch": epoch},
                           sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert rows[0]["script_sha256"] == hashlib.sha256(canonical.encode()).hexdigest()
    assert goal not in json.dumps(rows) and "Click New" not in json.dumps(rows)
    assert c._paused and result["stop_reason"] == "max_actions"


@pytest.mark.parametrize("operation,plan,field,value", [
    ("CLICK", "Click New", "mark_id", 1),
    ("TYPE", 'Type "hello"', "text", "hello"),
    ("KEY", "Press [enter]", "keys", "enter"),
])
def test_jev_review_is_one_exact_normal_act_approval(tmp_path, operation, plan, field, value):
    from agent_kit.jev_types import Answers
    from test_autopilot import Asker, answer
    answers = [answer(operation=operation)]
    if operation == "CLICK":
        answers.append(Answers(nouls={"on": .85}))
    asker = Asker(*answers)
    requests = 2 if operation == "CLICK" else 1
    instance, c, d, store = server(tmp_path, jev=asker)
    c.resume()
    response = tool(instance, "run", goal="Open a note", plan=[plan])
    result = response["structuredContent"]
    assert result["code"] == "approval_required" and not d.reports and len(asker.calls) == requests
    action = result["act"]
    assert action[field] == value
    approval = result["approval"]
    record = store.inspect(approval["approval_id"])
    assert record["action"]["action"] == {"CLICK": "click", "TYPE": "type_text", "KEY": "key"}[operation]
    assert record["action"]["observation_id"] == action["observation_id"]
    store.approve(approval["approval_id"], approval["action_digest"])
    completed = tool(instance, "run", goal="Open a note", plan=[plan], approval_id=approval["approval_id"])
    assert completed["structuredContent"]["ok"] and d.reports and len(asker.calls) == requests
    count = len(d.reports)
    assert tool(instance, "run", goal="Open a note", plan=[plan], approval_id=approval["approval_id"])["isError"]
    assert len(d.reports) == count and not instance._input_busy


def test_jev_run_description_and_schema(tmp_path):
    instance, _, _, _ = server(tmp_path)
    spec = next(item for item in instance.specs if item["name"] == "run")
    assert 'EXPECT SEE "statement"' in spec["description"]
    assert 'SEE "description"' in spec["description"] and "goal" in spec["description"]
    assert spec["inputSchema"]["properties"]["plan"]["maxItems"] == 12


@pytest.mark.parametrize("change", ["plan", "profile", "epoch", "screen", "pause"])
def test_jev_review_rejects_changed_binding_without_reasking_or_input(tmp_path, change):
    from agent_kit.jev_types import Answers
    from test_autopilot import Asker, answer
    asker = Asker(answer(), Answers(nouls={"on": .85}))
    instance, c, d, store = server(tmp_path, jev=asker)
    c.resume()
    result = tool(instance, "run", goal="goal", plan=["Click New"])["structuredContent"]
    approval = result["approval"]
    store.approve(approval["approval_id"], approval["action_digest"])
    args = dict(goal="goal", plan=["Click New"], approval_id=approval["approval_id"])
    if change == "plan":
        args["plan"] = ["Click Elsewhere"]
    elif change == "profile":
        args["profile"] = "human"
    elif change == "epoch":
        c.resume()
    elif change == "screen":
        output = io.BytesIO()
        Image.new("RGB", (320, 180), "black").save(output, "JPEG")
        d.image = output.getvalue()
    else:
        tool(instance, "control", command="pause")
    assert tool(instance, "run", **args)["isError"]
    assert not d.reports and len(asker.calls) == 2


def test_jev_full_audit_failure_precedes_perception_and_input(tmp_path, monkeypatch):
    from agent_kit.action_safety import SafetyError
    from test_autopilot import Asker, answer
    asker = Asker(answer())
    instance, c, d, store = server(tmp_path, autonomy="full", jev=asker)
    c.resume()
    d.calls.clear()
    monkeypatch.setattr(store, "begin_autonomous", lambda *a: (_ for _ in ()).throw(SafetyError("audit_begin_failed")))
    result = tool(instance, "run", goal="goal", plan=["Click New"])["structuredContent"]
    assert result["code"] == "audit_begin_failed" and not d.calls and not asker.calls
    assert not instance._input_busy and instance._autonomy_actions_admitted == 0


def test_jev_full_finalize_failure_retains_input_truth(tmp_path, monkeypatch):
    from agent_kit.action_safety import SafetyError
    from test_autopilot import Asker, answer
    instance, c, d, store = server(tmp_path, autonomy="full", jev=Asker(answer()))
    c.resume()
    monkeypatch.setattr(store, "finish_autonomous", lambda *a, **k: (_ for _ in ()).throw(SafetyError("audit_finalize_failed")))
    result = tool(instance, "run", goal="goal", plan=["Click New"], max_steps=1)["structuredContent"]
    assert result["code"] == "audit_finalize_failed" and result["inputs"] == 1 and d.reports
    assert not instance._input_busy and result["replay_permitted"] is False


def test_jev_factory_failure_never_exposes_path_or_exception_text(monkeypatch):
    import sys
    from types import SimpleNamespace
    from agent_kit import mcp_server

    def broken(**kwargs):
        raise OSError("fake-sensitive-key-file-detail")

    monkeypatch.setitem(sys.modules, "agent_kit.jev", SimpleNamespace(JevClient=broken))
    with pytest.raises(ValueError, match="--jev-key-file") as error:
        mcp_server._make_jev(key_file="fake-sensitive-key-file-detail",
                             url="https://synthetic.invalid", timeout_ms=2500)
    assert "fake-sensitive-key-file-detail" not in str(error.value)


def test_jev_factory_builds_the_real_client_from_an_env_key_file(tmp_path):
    # Integration of tracks J1 and J3: the server's factory must construct the
    # client with the parameters it really has (found at merge, 2026-11-13).
    from agent_kit import mcp_server
    from agent_kit.jev import JevClient
    key = tmp_path / "jev.env"
    key.write_text("# comment\nTYPESAFE_API_KEY=synthetic-key-never-output\n", encoding="utf-8")
    jev = mcp_server._make_jev(key_file=str(key), url="https://api.typesafe.ai/v1/systemone", timeout_ms=2500)
    assert isinstance(jev, JevClient)
    assert "synthetic-key-never-output" not in repr(jev) + str(jev.status())


def test_engine_receives_the_jev_asker_and_thresholds(tmp_path):
    from agent_kit.jev_types import Thresholds
    fake = object()
    thresholds = Thresholds(tap=.7)
    instance, *_ = server(tmp_path, jev=fake, jev_thresholds=thresholds)
    assert instance.engine.vision is fake and instance.engine.thresholds is thresholds
    off, *_ = server(tmp_path / "off")
    assert off.engine.vision is None




def test_jev_review_unverified_click_creates_no_approval_or_input(tmp_path, monkeypatch):
    from agent_kit.jev_types import Answers
    from test_autopilot import Asker, answer
    asker = Asker(answer(), Answers(nouls={"on": .8499}))
    instance, c, d, store = server(tmp_path, jev=asker)
    c.resume()
    monkeypatch.setattr(store, "request", lambda *a, **k: pytest.fail(
        "an unverified click must not create an approval request"))
    result = tool(instance, "run", goal="Open a note", plan=["Click New"])["structuredContent"]
    assert result["reason"] == "unverified_target" and result["needs_model"]
    assert len(asker.calls) == 2 and list(asker.calls[1][1]) == ["on"]
    assert "approval" not in result and "proposal" not in result and "act" not in result
    assert result["inputs"] == 0 and not d.reports and not instance._input_busy


@pytest.mark.parametrize("change", ["script", "profile", "epoch", "result_image"])
def test_run_approval_binds_program_profile_epoch_and_result_capture(tmp_path, change):
    instance, c, d, store = server(tmp_path)
    c.resume()
    approval = tool(instance, "run", script="KEY enter")["structuredContent"]["approval"]
    store.approve(approval["approval_id"], approval["action_digest"])
    args = {"script": "KEY enter", "approval_id": approval["approval_id"]}
    if change == "script":
        args["script"] = "KEY tab"
    elif change == "profile":
        args["profile"] = "human"
    elif change == "result_image":
        args["image"] = True
    else:
        c.resume()
    before = len(d.reports)
    assert tool(instance, "run", **args)["isError"]
    assert len(d.reports) == before


def test_exact_workflow_metadata_after_memory_omits_params(tmp_path):
    from agent_kit.retrieval import RetrievalService

    root = tmp_path / "catalog"
    root.mkdir()
    instance, _, device, _ = server(tmp_path, workflow_dir=root,
                                    workflow_save_dir=tmp_path / "saved",
                                    retrieval=RetrievalService(root))
    params = ("parameter_" + "x" * 155,)
    body = 'EXPECT "fixture_only_body_marker"'
    instance.engine.library.save_as("lookup", body, target_os="windows", params=params,
                                    description="Fixture lookup", successful=True)
    memory = tool(instance, "retrieve", backend="memory", query="lookup")["structuredContent"]
    assert memory["workflows"][0]["params_omitted"]
    name = memory["workflows"][0]["name"]
    full = tool(instance, "run", describe=name)["structuredContent"]["workflow"]
    assert body in full["script"]
    compact = tool(instance, "run", describe=name, summary=True)
    assert not compact["isError"]
    meta = compact["structuredContent"]["workflow"]
    assert meta == {key: value for key, value in full.items() if key != "script"}
    assert meta["params"] == list(params)
    assert all(item["type"] == "text" and "fixture_only_body_marker" not in item["text"]
               for item in compact["content"])
    assert tool(instance, "run", describe=name, summary=False)["structuredContent"]["workflow"] == full
    assert tool(instance, "run", describe="missing", summary=True)["isError"]
    assert tool(instance, "run", describe=name, summary=True, image=True)["isError"]
    assert tool(instance, "run", list=True, summary=True)["isError"]
    assert tool(instance, "run", match="lookup", summary=True)["isError"]
    assert not device.calls
