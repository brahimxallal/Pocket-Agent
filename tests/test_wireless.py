"""Synthetic wireless tests: no real screen, credentials or hardware."""
import importlib.util
import copy
import json
import time
import pytest


from wireless_fake_legacy import FakeDevice


def bridge():
    from wireless_kvm.bridge import Bridge
    d = FakeDevice()
    return Bridge(d), d


def test_text_prevalidates_entire_string_and_requires_layout():
    b, d = bridge()
    b.connect()
    before = len(d.calls)
    with pytest.raises(ValueError):
        b.action("type_text", {"text": "hello🙂", "layout": "fr"}, "one")
    assert len(d.calls) == before
    with pytest.raises(ValueError):
        b.action("type_text", {"text": "hello"}, "two")


def test_french_typing_reuses_existing_mapping():
    import json
    b, d = bridge()
    b.connect()
    b.action("type_text", {"text": "a", "layout": "fr"}, "one")
    reports = [bytes.fromhex(json.loads(body)["report"]) for _, p, body in d.calls if p == "/command"]
    assert reports[0][2] == 0x14  # French a is physical KeyQ
    assert reports[-1] == bytes(12)


@pytest.mark.parametrize("release_result", ["acknowledged", "rejected", "lost_ack"])
def test_typing_deadline_releases_pressed_key_without_replaying(release_result, monkeypatch):
    from types import SimpleNamespace
    from wireless_kvm import bridge as module
    b, d = bridge()
    b.connect()
    now, releases = [100.0], []
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    original = d.request

    def deadline_after_press(method, path, body=b""):
        if path == "/release":
            releases.append(now[0])
            if release_result == "lost_ack":
                d.calls.append((method, path, body))
                raise TimeoutError("synthetic neutral release ACK lost")
            ack, headers, data = original(method, path, body)
            ack["ok"] = release_result == "acknowledged"
            return ack, headers, data
        result = original(method, path, body)
        if path == "/command":
            now[0] += 30.01
        return result

    d.request = deadline_after_press
    args = {"text": "ab", "layout": "fr"}
    result = b.action("type_text", args, "deadline")
    reports = [bytes.fromhex(json.loads(body)["report"]) for _, path, body in d.calls if path == "/command"]
    assert len(reports) == 1 and reports[0][2] == 0x14
    assert releases == [130.01]  # Cleanup is permitted after the input deadline.
    assert result["outcome"] == "unknown" and result["reports_acknowledged"] == 1
    assert result["physical_release_confirmed"] is (release_result == "acknowledged")
    assert b.session is None and not b.held and not b.buttons
    calls = list(d.calls)
    assert b.action("type_text", args, "deadline") == result
    assert d.calls == calls  # Neither the partial text nor cleanup is replayed.
    with pytest.raises(ValueError, match="disconnected"):
        b.action("type_text", args, "another-request")
    assert d.calls == calls


def test_fast_typing_completes_231_characters_within_action_deadline(monkeypatch):
    from types import SimpleNamespace
    from wireless_kvm import bridge as module
    b, d = bridge()
    b.connect()
    now, sent_at = [100.0], []
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    original = d.request

    def slow_link(method, path, body=b""):
        if path == "/command":
            sent_at.append(now[0])
            now[0] += .055
        return original(method, path, body)

    def delay(seconds):
        now[0] += seconds
        return False

    d.request = slow_link
    monkeypatch.setattr(b.cancelled, "wait", delay)
    result = b.action("type_text", {"text": "a" * 231, "layout": "fr"}, "long-text")
    assert result["outcome"] == "acknowledged" and result["reports_acknowledged"] == 462
    assert len(sent_at) == 462 and max(sent_at) < 130
    assert now[0] - 100 == pytest.approx(27.72)
    assert all(path != "/release" for _, path, _ in d.calls)
    assert "physical_release_confirmed" not in result


def test_repeated_request_does_not_move_twice_and_collision_rejected():
    b, d = bridge()
    b.connect()
    first = b.action("move", {"dx": 12, "dy": -4}, "one")
    count = len(d.calls)
    assert b.action("move", {"dx": 12, "dy": -4}, "one") == first
    assert len(d.calls) == count
    with pytest.raises(ValueError):
        b.action("move", {"dx": 13, "dy": -4}, "one")


def test_lost_ack_not_retried_and_requires_explicit_reconnect():
    b, d = bridge()
    b.connect()
    d.fail = True
    result = b.action("move", {"dx": 1, "dy": 2}, "one")
    assert result["outcome"] == "unknown"
    count = len(d.calls)
    assert b.action("move", {"dx": 1, "dy": 2}, "one") == result
    assert len(d.calls) == count
    with pytest.raises(ValueError):
        b.action("move", {"dx": 1, "dy": 2}, "two")


@pytest.mark.parametrize("args", [{"dx": True, "dy": 0}, {"dx": 128, "dy": 0}, {"x": 1, "y": 2}, {"dx": 1.5, "dy": 0}])
def test_relative_validation(args):
    b, d = bridge()
    b.connect()
    n = len(d.calls)
    with pytest.raises(ValueError):
        b.action("move", args, "one")
    assert len(d.calls) == n


@pytest.mark.parametrize("raw", [False, True])
def test_stale_frame_never_returned(raw):
    b, d = bridge()
    d.frame_age = 900
    with pytest.raises(ValueError, match="stale"):
        b.screenshot(raw=raw)


@pytest.mark.parametrize("raw", [False, True])
def test_repeated_frame_not_claimed_fresh(raw):
    b, d = bridge()
    assert b.screenshot(raw=raw)["mimeType"] == "image/jpeg"
    with pytest.raises(ValueError, match="new frame"):
        b.screenshot(raw=raw)


def test_raw_screenshot_preserves_jpeg_and_legacy_metadata(monkeypatch):
    import base64
    monkeypatch.setattr(time, "monotonic", lambda: 1.0)
    raw_bridge, _ = bridge()
    legacy_bridge, _ = bridge()
    raw = raw_bridge.screenshot(raw=True)
    legacy = legacy_bridge.screenshot()
    assert raw["data"] == b"\xff\xd8synthetic\xff\xd9"
    assert isinstance(legacy["data"], str)
    assert base64.b64decode(legacy.pop("data"), validate=True) == raw.pop("data")
    assert raw == legacy


@pytest.mark.parametrize("raw", [False, True])
@pytest.mark.parametrize("invalid", ["start", "end", "oversized"])
def test_screenshot_rejects_invalid_jpeg_envelope(raw, invalid):
    from wireless_kvm.bridge import MAX_FRAME
    b, d = bridge()
    request = d.request
    image = {"start": b"bad\xff\xd9", "end": b"\xff\xd8bad",
             "oversized": b"\xff\xd8" + b"x" * (MAX_FRAME - 3) + b"\xff\xd9"}[invalid]
    def frame_request(method, path, body=b""):
        result, headers, _ = request(method, path, body)
        return result, headers, image
    d.request = frame_request
    with pytest.raises(ValueError, match="Invalid JPEG envelope"):
        b.screenshot(raw=raw)


def test_keyboard_overlapping_modifiers():
    import json
    b, d = bridge()
    b.connect()
    b.action("key_down", {"key": "ctrl+a"}, "one")
    b.action("key_down", {"key": "ctrl+b"}, "two")
    b.action("key_up", {"key": "ctrl+a"}, "three")
    report = bytes.fromhex(json.loads(d.calls[-1][2])["report"])
    assert report[0] == 1 and report[2] == 5


def test_no_absolute_capability():
    b, d = bridge()
    assert b.status()["capabilities"]["absolute_mouse"] is False


@pytest.mark.parametrize("capture,promicro", [(False, False), (False, True), (True, False), (True, True)])
def test_absolute_capability_peer_matrix(capture, promicro):
    from wireless_kvm.bridge import Bridge
    d = FakeDevice(capture, promicro)
    b = Bridge(d)
    connected = b.connect()
    status = b.status()
    ready = capture and promicro
    reason = "legacy_capture" if not capture else "ready" if promicro else "legacy_promicro"
    for evidence in (connected["absolute_pointer"], status["absolute_pointer"]):
        assert evidence == {"revision": 1, "capture": capture, "promicro": ready,
                            "ready": ready, "reason": reason}
    assert status["capabilities"]["absolute_mouse"] is ready
    assert status["control_connected"] is True
    assert b.action("move", {"dx": 12, "dy": -4}, "relative")["outcome"] == "acknowledged"
    import json
    body = json.loads(d.calls[-1][2])
    assert set(body) == {"session", "seq", "report"}
    assert bytes.fromhex(body["report"]) == bytes(9) + bytes([12, 252, 0])


def capable_bridge():
    from wireless_kvm.bridge import Bridge
    d = FakeDevice(True, True)
    return Bridge(d), d


# In-memory HTTP contract evidence only; this does not execute the ESP-IDF handler.
def test_typed_http_fake_response_and_legacy_rejection():
    payload = {"session": "a" * 32, "seq": 1, "op": "absolute", "report": "12345678" + "00" * 8}
    new = FakeDevice(True, True)
    ack, _, _ = new.request("POST", "/command", json.dumps(payload).encode())
    assert ack == {"ok": True, "seq": 1, "op": "absolute"}
    old = FakeDevice()
    with pytest.raises(ValueError):
        old.request("POST", "/command", json.dumps(payload).encode())
    payload.pop("op")
    payload["report"] = "00" * 12
    assert old.request("POST", "/command", json.dumps(payload).encode())[0] == {"ok": True, "seq": 1}


@pytest.mark.parametrize("change", [
    {"op": "relative"}, {"op": 4}, {"extra": 0}, {"report": "AB" * 12},
    {"report": "00" * 11}, {"report": "00" * 13}, {"report": "80" + "00" * 11},
    {"report": "00008000" + "00" * 8}, {"report": "00" * 11 + "01"},
    {"report": None}, {"seq": True}, {"seq": 0},
    {"op": "absolute\u0000suffix"}, {"report": "00" * 12 + "\u0000suffix"},
])
def test_typed_http_fake_rejects_invalid_shape(change):
    d = FakeDevice(True, True)
    payload = {"session": "a" * 32, "seq": 1, "op": "absolute", "report": "00" * 12}
    payload.update(change)
    with pytest.raises(ValueError):
        d.request("POST", "/command", json.dumps(payload).encode())


def command_bodies(device):
    return [json.loads(body) for _, path, body in device.calls if path == "/command"]


@pytest.mark.parametrize("x,y,encoded", [
    (0, 0, "00000000"), (1, 1, "7fff7fff"), (1, 0, "7fff0000"),
    (0, 1, "00007fff"), (0.5, 0.5, "40004000"), (0.25, 0.75, "20005fff"),
    (0.5 / 32767, 1.5 / 32767, "00000002"),
])
def test_move_absolute_encoding(x, y, encoded):
    b, d = capable_bridge()
    b.connect()
    result = b.action("move_absolute", {"x": x, "y": y}, "position")
    assert result["outcome"] == "acknowledged" and result["reports_acknowledged"] == 1
    assert command_bodies(d) == [{"session": "a" * 32, "seq": 1, "op": "absolute", "report": encoded + "00" * 8}]
    assert [p for _, p, _ in d.calls] == ["/connect", "/status", "/command"]
    before = len(d.calls)
    assert b.action("move_absolute", {"x": x, "y": y}, "position") == result
    assert len(d.calls) == before


@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("value", [True, False, "0.5", None, float("nan"), float("inf"), -float("inf"), -0.01, 1.01, 10**400, [], {}])
def test_move_absolute_invalid_numbers(axis, value):
    b, d = capable_bridge()
    b.connect()
    before = len(d.calls)
    args = {"x": 0, "y": 1, axis: value}
    with pytest.raises(ValueError):
        b.action("move_absolute", args, "bad")
    assert len(d.calls) == before and "bad" not in b.history


@pytest.mark.parametrize("args", [{}, {"x": 0}, {"y": 1}, {"x": 0, "y": 1, "dx": 0}])
def test_move_absolute_missing_or_extra(args):
    b, d = capable_bridge()
    b.connect()
    before = len(d.calls)
    with pytest.raises(ValueError):
        b.action("move_absolute", args, "bad")
    assert len(d.calls) == before


def test_move_absolute_preserves_holds_without_sending_them():
    b, d = capable_bridge()
    b.connect()
    b.action("key_down", {"key": "ctrl+a"}, "key")
    b.action("button", {"button": "right", "down": True}, "button")
    held = b.held.copy()
    b.action("move_absolute", {"x": 0, "y": 0}, "move")
    assert len(command_bodies(d)) == 3
    assert command_bodies(d)[-1]["report"] == "00" * 12
    assert b.held == held and b.buttons == 2
    b.last_input = time.monotonic() - 2
    b.action("move_absolute", {"x": 1, "y": 1}, "expired")
    assert not b.held and b.buttons == 0
    b.action("move", {"dx": 1, "dy": -1}, "relative")
    assert command_bodies(d)[-1] == {"session": "a" * 32, "seq": 5, "report": "00" * 9 + "01ff00"}


@pytest.mark.parametrize("ack", [
    {"ok": True, "seq": 1}, {"ok": True, "seq": 1, "op": "relative"},
    {"ok": True, "seq": 2, "op": "absolute"}, {"ok": True, "seq": True, "op": "absolute"},
    {"ok": True, "seq": 1.0, "op": "absolute"}, {"ok": 1, "seq": 1, "op": "absolute"},
    {"ok": False, "seq": 1, "op": "absolute"},
])
def test_move_absolute_requires_exact_ack(ack):
    b, d = capable_bridge()
    b.connect()
    original = d.request
    def response(method, path, body=b""):
        result = original(method, path, body)
        return (ack, {}, b"") if path == "/command" else result
    d.request = response
    result = b.action("move_absolute", {"x": 0, "y": 1}, "bad-ack")
    assert result["outcome"] == "unknown" and result["reports_acknowledged"] == 0
    assert b.session is None and not b.absolute_pointer["ready"]
    assert len(command_bodies(d)) == 1
    before = len(d.calls)
    assert b.action("move_absolute", {"x": 0, "y": 1}, "bad-ack") == result
    assert len(d.calls) == before


@pytest.mark.parametrize("button,bit", [(None, 1), ("left", 1), ("right", 2), ("middle", 4)])
def test_click_absolute_order_holds_and_delay(button, bit, monkeypatch):
    b, d = capable_bridge()
    b.connect()
    other = 2 if bit != 2 else 4
    b.action("key_down", {"key": "ctrl+a"}, "key")
    b.action("button", {"button": "right" if other == 2 else "middle", "down": True}, "other")
    held = b.held.copy()
    waits = []
    monkeypatch.setattr(b.cancelled, "wait", lambda delay: waits.append((delay, len(command_bodies(d)))))
    args = {"x": 0.25, "y": 0.75}
    if button is not None:
        args["button"] = button
    result = b.action("click_absolute", args, "click-at")
    assert result["outcome"] == "acknowledged" and result["reports_acknowledged"] == 3
    commands = command_bodies(d)
    assert commands[2] == {"session": "a" * 32, "seq": 3, "op": "absolute", "report": "20005fff" + "00" * 8}
    for index, buttons in ((3, other | bit), (4, other)):
        assert set(commands[index]) == {"session", "seq", "report"}
        assert commands[index]["seq"] == index + 1
        assert bytes.fromhex(commands[index]["report"]) == bytes([1, 0, 4, 0, 0, 0, 0, 0, buttons, 0, 0, 0])
    assert waits == [(0.025, 4)]
    assert b.held == held and b.buttons == other


@pytest.mark.parametrize("args", [
    {"x": 0}, {"y": 0}, {"x": 0, "y": 2}, {"x": False, "y": 0},
    {"x": 0, "y": "1"}, {"x": 0, "y": 0, "button": "back"},
    {"x": 0, "y": 0, "button": []}, {"x": 0, "y": 0, "button": None},
    {"x": 0, "y": 0, "down": True},
])
def test_click_absolute_prevalidates_all(args):
    b, d = capable_bridge()
    b.connect()
    before = len(d.calls)
    with pytest.raises(ValueError):
        b.action("click_absolute", args, "invalid")
    assert len(d.calls) == before and "invalid" not in b.history


def test_click_absolute_rejects_held_button_and_clears_expired_holds():
    b, d = capable_bridge()
    b.connect()
    b.action("key_down", {"key": "shift"}, "key")
    b.action("button", {"button": "left", "down": True}, "button")
    before = len(d.calls)
    with pytest.raises(ValueError, match="already held"):
        b.action("click_absolute", {"x": 0, "y": 1}, "held")
    assert len(d.calls) == before
    b.last_input = time.monotonic() - 2
    result = b.action("click_absolute", {"x": 0, "y": 1}, "expired")
    assert result["outcome"] == "acknowledged" and not b.held and b.buttons == 0
    assert command_bodies(d)[-2]["report"] == "00" * 8 + "01000000"
    assert command_bodies(d)[-1]["report"] == "00" * 12


@pytest.mark.parametrize("stage", [1, 2, 3])
@pytest.mark.parametrize("failure", ["lost", "wrong_seq", "failed", "boolean_seq", "float_seq", "cancel"])
def test_click_absolute_stops_at_each_stage(stage, failure):
    b, d = capable_bridge()
    b.connect()
    original = d.request
    def interrupted(method, path, body=b""):
        result = original(method, path, body)
        if path == "/command" and len(command_bodies(d)) == stage:
            ack = result[0]
            if failure == "lost":
                raise TimeoutError("synthetic lost ACK")
            if failure == "wrong_seq":
                ack["seq"] += 1
            elif failure == "failed":
                ack["ok"] = False
            elif failure == "boolean_seq":
                ack["seq"] = True
            elif failure == "float_seq":
                ack["seq"] = float(ack["seq"])
            elif failure == "cancel":
                b.cancelled.set()
        return result
    d.request = interrupted
    result = b.action("click_absolute", {"x": 1, "y": 0}, "partial")
    assert result["outcome"] == "unknown"
    assert result["reports_acknowledged"] == (stage if failure == "cancel" else stage - 1)
    assert len(command_bodies(d)) == stage
    assert b.session is None and not b.absolute_pointer["ready"] and not b.held and not b.buttons
    before = len(d.calls)
    assert b.action("click_absolute", {"x": 1, "y": 0}, "partial") == result
    assert len(d.calls) == before
    with pytest.raises(ValueError):
        b.action("click_absolute", {"x": 1, "y": 0}, "new")
    assert len(d.calls) == before


def mcp_request(server, method, params=None, modern=False):
    params = dict(params or {})
    if modern:
        params["_meta"] = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                           "io.modelcontextprotocol/clientCapabilities": {}}
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})["result"]


@pytest.mark.parametrize("modern", [False, True])
def test_absolute_mcp_discovery_and_schema(modern):
    from wireless_kvm.mcp import Server
    b, d = capable_bridge()
    server = Server(b)
    if modern:
        assert mcp_request(server, "server/discover", modern=True)["resultType"] == "complete"
    else:
        mcp_request(server, "initialize", {"protocolVersion": "2025-11-25"})
    assert len(mcp_request(server, "tools/list", modern=modern)["tools"]) == 13
    assert not d.calls
    b.connect()
    before = len(d.calls)
    listed = mcp_request(server, "tools/list", modern=modern)
    assert len(d.calls) == before and len(listed["tools"]) == 15
    if modern:
        assert listed["ttlMs"] == 0 and listed["cacheScope"] == "private"
    for name in ("move_absolute", "click_absolute"):
        schema = next(t["inputSchema"] for t in listed["tools"] if t["name"] == name)
        assert set(schema["required"]) == {"x", "y", "request_id"}
        assert schema["additionalProperties"] is False
        for axis in ("x", "y"):
            assert schema["properties"][axis]["type"] == "number"
            assert schema["properties"][axis]["minimum"] == 0 and schema["properties"][axis]["maximum"] == 1
        called = mcp_request(server, "tools/call", {"name": name, "arguments": {"x": 0, "y": 0.5, "request_id": name}}, modern)
        assert called["isError"] is False
    d.status_response["control_connected"] = False
    b.status()
    assert len(mcp_request(server, "tools/list", modern=modern)["tools"]) == 13


@pytest.mark.parametrize("name", ["move_absolute", "click_absolute"])
@pytest.mark.parametrize("change", [
    {"x": True}, {"y": False}, {"x": "0"}, {"y": None}, {"x": float("nan")},
    {"y": float("inf")}, {"x": -0.1}, {"y": 1.1}, {"x": 10**400}, {"extra": 1},
    {"request_id": 1}, {"request_id": ""}, {"x": []},
])
def test_absolute_mcp_invalid_arguments(name, change):
    from wireless_kvm.mcp import Server
    b, d = capable_bridge()
    b.connect()
    args = {"x": 0.5, "y": 0.5, "request_id": "bad", **change}
    before = len(d.calls)
    result = mcp_request(Server(b), "tools/call", {"name": name, "arguments": args}, modern=True)
    assert result["isError"] and "Unknown tool" not in result["content"][0]["text"]
    assert len(d.calls) == before


@pytest.mark.parametrize("name", ["move_absolute", "click_absolute"])
@pytest.mark.parametrize("missing", ["x", "y", "request_id"])
def test_absolute_mcp_required_arguments(name, missing):
    from wireless_kvm.mcp import Server
    b, d = capable_bridge()
    args = {"x": 0, "y": 1, "request_id": "bad"}
    del args[missing]
    result = mcp_request(Server(b), "tools/call", {"name": name, "arguments": args}, modern=True)
    assert result["isError"] and "Missing or unknown tool arguments" in result["content"][0]["text"]
    assert not d.calls


@pytest.mark.parametrize("name", ["move_absolute", "click_absolute"])
@pytest.mark.parametrize("capture,promicro", [(False, False), (False, True), (True, False)])
def test_absolute_mcp_and_direct_calls_gate_unsupported_peers(name, capture, promicro):
    from wireless_kvm.bridge import Bridge
    from wireless_kvm.mcp import Server
    d = FakeDevice(capture, promicro)
    b = Bridge(d)
    b.connect()
    before = len(d.calls)
    with pytest.raises(ValueError, match="Absolute pointer unavailable"):
        b.action(name, {"x": 0, "y": 0}, "direct")
    result = mcp_request(Server(b), "tools/call", {"name": name, "arguments": {"x": 0, "y": 0, "request_id": "mcp"}}, modern=True)
    assert result["isError"] and "Absolute pointer unavailable" in result["content"][0]["text"]
    assert len(d.calls) == before


@pytest.mark.parametrize("name", ["move_absolute", "click_absolute"])
@pytest.mark.parametrize("failed", [False, True])
def test_absolute_mcp_retained_result_after_capability_loss(name, failed):
    from wireless_kvm.mcp import Server
    b, d = capable_bridge()
    b.connect()
    original = d.request
    def lose_ack(method, path, body=b""):
        result = original(method, path, body)
        if failed and path == "/command":
            raise TimeoutError("synthetic ACK loss")
        return result
    d.request = lose_ack
    server = Server(b)
    params = {"name": name, "arguments": {"x": 0.25, "y": 0.75, "request_id": "retained"}}
    result = mcp_request(server, "tools/call", params, modern=True)
    assert result["isError"] is failed
    assert json.loads(result["content"][0]["text"])["outcome"] == ("unknown" if failed else "acknowledged")
    d.status_response["control_connected"] = False
    b.status()
    before = len(d.calls)
    assert mcp_request(server, "tools/call", params, modern=True) == result
    assert len(d.calls) == before
    params["arguments"]["x"] = 0
    collision = mcp_request(server, "tools/call", params, modern=True)
    assert collision["isError"] and "collision" in collision["content"][0]["text"]
    assert len(d.calls) == before
    with pytest.raises(ValueError):
        b.action(name, {"x": 1, "y": 0}, "new")
    assert len(d.calls) == before


@pytest.mark.parametrize("trigger", ["status", "command"])
def test_relative_transient_offline_requires_explicit_reconnect(trigger):
    b, d = capable_bridge()
    b.connect()
    b.action("key_down", {"key": "ctrl"}, "held")
    if trigger == "status":
        d.status_response["control_connected"] = False
        assert b.status()["control_connected"] is False
    else:
        d.fail = True
        assert b.action("move", {"dx": 1, "dy": 0}, "offline")["outcome"] == "unknown"
        d.fail = False
    d.status_response["control_connected"] = True
    assert b.status()["control_connected"] is False  # Link recovery is not reconnect.
    before = len(d.calls)
    with pytest.raises(ValueError, match="explicitly connect"):
        b.action("move", {"dx": 1, "dy": 0}, "after-outage")
    assert len(d.calls) == before and not b.held and not b.buttons
    b.connect()
    assert b.action("move", {"dx": 1, "dy": 0}, "after-reconnect")["outcome"] == "acknowledged"
    assert command_bodies(d)[-1]["report"] == "00" * 9 + "010000"


@pytest.mark.parametrize("point", ["before", 1, 2, 3, "delay"])
@pytest.mark.parametrize("kind", ["cancel", "deadline"])
def test_absolute_click_interruption_and_neutral_close(point, kind, monkeypatch):
    from types import SimpleNamespace
    from wireless_kvm import bridge as module
    b, d = capable_bridge()
    b.connect()
    now = [time.monotonic()]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    def interrupt():
        if kind == "cancel":
            b.cancelled.set()
        else:
            now[0] += 31
    original = d.request
    def interrupted(method, path, body=b""):
        result = original(method, path, body)
        if path == "/command" and len(command_bodies(d)) == point:
            interrupt()
        if path == "/status" and point == "before" and kind == "cancel":
            interrupt()
        return result
    d.request = interrupted
    if point == "delay":
        monkeypatch.setattr(b.cancelled, "wait", lambda delay: interrupt())
    if point == "before" and kind == "deadline":
        # Cross the deadline between action start and its first loop check.
        ticks = iter([now[0], now[0], now[0] + 31])
        monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    result = b.action("click_absolute", {"x": 0, "y": 1}, "interrupted")
    expected = 0 if point == "before" else 2 if point == "delay" else point
    assert result["outcome"] == "unknown" and result["reports_acknowledged"] == expected
    assert len(command_bodies(d)) == expected and b.session is None
    before = len(d.calls)
    assert b.action("click_absolute", {"x": 0, "y": 1}, "interrupted") == result
    assert len(d.calls) == before
    b.close()
    assert d.calls[-1] == ("POST", "/release", b"{}")
    assert len(command_bodies(d)) == expected


@pytest.mark.parametrize("loss", ["boot", "session", "capability", "status_failure"])
def test_absolute_refresh_blocks_new_input_after_loss(loss):
    b, d = capable_bridge()
    b.connect()
    b.action("move_absolute", {"x": 0.5, "y": 0.5}, "original")
    if loss == "boot":
        d.status_response["boot_id"] = "c" * 32
    elif loss == "session":
        d.status_response["control_connected"] = False
    elif loss == "capability":
        d.status_response["absolute_pointer"].update(ready=False, reason="reconnect_required")
    else:
        d.fail = True
    with pytest.raises((ValueError, TimeoutError)):
        b.action("click_absolute", {"x": 1, "y": 1}, "blocked")
    assert len(command_bodies(d)) == 1 and "blocked" not in b.history
    d.fail = False
    d.status_response.update(boot_id="b" * 32, control_connected=True)
    d.status_response["absolute_pointer"].update(ready=True, reason="ready")
    assert not b.status()["capabilities"]["absolute_mouse"]
    b.connect()
    before = len(d.calls)
    b.action("move_absolute", {"x": 0.5, "y": 0.5}, "original")
    assert len(d.calls) == before  # Reconnect never replays a retained action.
    assert b.action("move_absolute", {"x": 0, "y": 0}, "fresh")["outcome"] == "acknowledged"
    b.close()
    assert d.calls[-1] == ("POST", "/release", b"{}")
    assert len(command_bodies(d)) == 2


@pytest.mark.parametrize("name", ["move_absolute", "click_absolute"])
def test_absolute_history_bound_and_operation_collision(name):
    b, d = capable_bridge()
    b.connect()
    result = b.action(name, {"x": 0, "y": 0}, "retained")
    before = len(d.calls)
    other = "click_absolute" if name == "move_absolute" else "move_absolute"
    with pytest.raises(ValueError, match="collision"):
        b.action(other, {"x": 0, "y": 0}, "retained")
    for i in range(4095):
        b.history[str(i)] = (b"", {})
    with pytest.raises(ValueError, match="history full"):
        b.action(name, {"x": 0, "y": 0}, "new")
    assert b.action(name, {"x": 0, "y": 0}, "retained") == result
    assert len(d.calls) == before and len(b.history) == 4096
    assert b.action("release_all", {}, "neutral")["outcome"] == "acknowledged"
    assert len(b.history) == 4096 and d.calls[-1] == ("POST", "/release", b"{}")


@pytest.mark.parametrize("pause", ["status", "position_ack", "press_ack", "press_delay"])
def test_absolute_click_does_not_restore_holds_expired_during_request(pause, monkeypatch):
    from types import SimpleNamespace
    from wireless_kvm import bridge as module
    b, d = capable_bridge()
    b.connect()
    b.action("key_down", {"key": "ctrl"}, "key")
    b.action("button", {"button": "right", "down": True}, "button")
    now = [time.monotonic()]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    original = d.request
    def delayed(method, path, body=b""):
        result = original(method, path, body)
        if ((pause == "status" and path == "/status")
                or (path == "/command" and len(command_bodies(d)) == {"position_ack": 3, "press_ack": 4}.get(pause))):
            now[0] += 2  # The endpoint watchdog can have expired while waiting.
        return result
    d.request = delayed
    if pause == "press_delay":
        def delayed_wait(delay):
            now[0] += 2
        monkeypatch.setattr(b.cancelled, "wait", delayed_wait)
    result = b.action("click_absolute", {"x": 0, "y": 1}, "click-at")
    assert result["outcome"] == "acknowledged" and result["reports_acknowledged"] == 3
    commands = command_bodies(d)
    assert len(commands) == 5 and commands[2]["op"] == "absolute"
    if pause in ("status", "position_ack"):
        assert commands[3]["report"] == "00" * 8 + "01000000"
    assert commands[4]["report"] == "00" * 12
    assert not b.held and not b.buttons


def test_absolute_move_does_not_restore_holds_after_slow_ack(monkeypatch):
    from types import SimpleNamespace
    from wireless_kvm import bridge as module
    b, d = capable_bridge()
    b.connect()
    b.action("key_down", {"key": "ctrl"}, "key")
    now = [time.monotonic()]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    original = d.request
    def delayed(method, path, body=b""):
        result = original(method, path, body)
        if path == "/command" and json.loads(body).get("op") == "absolute":
            now[0] += 2
        return result
    d.request = delayed
    assert b.action("move_absolute", {"x": 0, "y": 0}, "position")["outcome"] == "acknowledged"
    assert not b.held
    b.action("move", {"dx": 0, "dy": 1}, "relative")
    assert command_bodies(d)[-1]["report"] == "00" * 10 + "0100"


@pytest.mark.parametrize("field,value,reason", [
    ("revision", 2, "unsupported_revision"), ("revision", True, "invalid_capability"),
    ("revision", "1", "invalid_capability"), ("revision", 1.0, "invalid_capability"),
    ("capture", False, "invalid_capability"), ("promicro", False, "invalid_capability"),
    ("ready", False, "invalid_capability"), ("capture", 1, "invalid_capability"),
    ("promicro", "true", "invalid_capability"), ("ready", 1, "invalid_capability"),
    ("reason", "unbounded peer text", "invalid_capability"),
])
def test_absolute_capability_invalid_evidence(field, value, reason):
    b, d = capable_bridge()
    for response in (d.connect_response, d.status_response):
        response["absolute_pointer"][field] = value
    assert b.connect()["absolute_pointer"]["ready"] is False
    evidence = b.status()["absolute_pointer"]
    assert evidence["ready"] is False and evidence["reason"] == reason
    assert b.action("scroll", {"amount": 1}, "legacy")["outcome"] == "acknowledged"


@pytest.mark.parametrize("field", ["revision", "capture", "promicro", "ready", "reason"])
def test_absolute_capability_missing_fields(field):
    b, d = capable_bridge()
    for response in (d.connect_response, d.status_response):
        del response["absolute_pointer"][field]
    assert b.connect()["absolute_pointer"]["reason"] == "invalid_capability"
    assert b.status()["capabilities"]["absolute_mouse"] is False


@pytest.mark.parametrize("value", [None, False, [], "ready"])
def test_absolute_capability_malformed_object(value):
    b, d = capable_bridge()
    d.connect_response["absolute_pointer"] = d.status_response["absolute_pointer"] = value
    assert b.connect()["absolute_pointer"]["reason"] == "invalid_capability"
    assert b.status()["capabilities"]["absolute_mouse"] is False


@pytest.mark.parametrize("boot", [None, "", "b" * 31, "B" * 32, 123])
def test_absolute_capability_requires_connect_boot(boot):
    b, d = capable_bridge()
    if boot is None:
        del d.connect_response["boot_id"]
    else:
        d.connect_response["boot_id"] = boot
    assert b.connect()["absolute_pointer"]["reason"] == "invalid_capability"
    assert b.status()["capabilities"]["absolute_mouse"] is False


@pytest.mark.parametrize("change", ["boot", "disconnect", "missing_connected", "nonboolean_connected", "missing_boot"])
def test_absolute_capability_status_revokes_session(change):
    b, d = capable_bridge()
    b.connect()
    if change == "boot":
        d.status_response["boot_id"] = "c" * 32
    elif change == "disconnect":
        d.status_response["control_connected"] = False
    elif change == "missing_connected":
        del d.status_response["control_connected"]
    elif change == "nonboolean_connected":
        d.status_response["control_connected"] = 1
    else:
        del d.status_response["boot_id"]
    status = b.status()
    assert status["capabilities"]["absolute_mouse"] is False
    assert status["control_connected"] is False and b.session is None
    assert status["absolute_pointer"]["reason"] == "reconnect_required"
    d.status_response.update(boot_id="b" * 32, control_connected=True)
    assert b.status()["capabilities"]["absolute_mouse"] is False
    assert b.session is None
    assert b.connect()["absolute_pointer"]["ready"] is True


@pytest.mark.parametrize("change", ["missing", "malformed", "revision", "unsupported"])
def test_absolute_capability_status_cannot_restore_revoked_evidence(change):
    b, d = capable_bridge()
    b.connect()
    original = copy.deepcopy(d.status_response)
    if change == "missing":
        del d.status_response["absolute_pointer"]
    elif change == "malformed":
        d.status_response["absolute_pointer"]["promicro"] = "true"
    elif change == "revision":
        d.status_response["absolute_pointer"]["revision"] = 2
    else:
        d.status_response["absolute_pointer"].update(promicro=False, ready=False, reason="legacy_promicro")
    assert b.status()["capabilities"]["absolute_mouse"] is False
    d.status_response = original
    assert b.status()["capabilities"]["absolute_mouse"] is False
    assert b.session is not None  # Relative session is still confirmed.
    assert b.connect()["absolute_pointer"]["ready"] is True


def test_absolute_capability_status_never_connects_or_upgrades_legacy_session():
    b, d = capable_bridge()
    assert b.status()["capabilities"]["absolute_mouse"] is False
    assert b.session is None and [p for _, p, _ in d.calls] == ["/status"]
    del d.connect_response["absolute_pointer"]
    assert b.connect()["absolute_pointer"]["reason"] == "legacy_capture"
    assert b.status()["capabilities"]["absolute_mouse"] is False


@pytest.mark.parametrize("operation", ["status", "connect", "move", "release_all"])
def test_absolute_capability_failed_request_requires_connect(operation):
    b, d = capable_bridge()
    b.connect()
    d.fail = True
    if operation in ("status", "connect"):
        with pytest.raises(TimeoutError):
            getattr(b, operation)()
    else:
        result = b.action(operation, {"dx": 1, "dy": 0} if operation == "move" else {}, "failure")
        assert result["outcome"] == "unknown"
    d.fail = False
    status = b.status()
    assert status["capabilities"]["absolute_mouse"] is False and b.session is None
    assert status["absolute_pointer"]["reason"] == "uart_usb_unconfirmed"
    assert sum(p == "/connect" for _, p, _ in d.calls) == (2 if operation == "connect" else 1)
    assert b.connect()["absolute_pointer"]["ready"] is True


def test_absolute_capability_refresh_guard_and_close():
    b, d = capable_bridge()
    with b.lock, pytest.raises(ValueError, match="reconnect_required"):
        b._require_absolute()
    assert not d.calls
    b.connect()
    with b.lock:
        b._require_absolute()  # T09 calls this only after complete argument validation.
    assert [p for _, p, _ in d.calls] == ["/connect", "/status"]
    d.status_response["absolute_pointer"].update(ready=False, reason="uart_usb_unconfirmed")
    with b.lock, pytest.raises(ValueError, match="uart_usb_unconfirmed"):
        b._require_absolute()
    assert not any(p == "/command" for _, p, _ in d.calls)
    b.close()
    d.status_response["absolute_pointer"].update(ready=True, reason="ready")
    assert b.status()["capabilities"]["absolute_mouse"] is False and b.session is None


def test_idle_watchdog_clears_held_state_but_allows_new_action():
    import json
    b, d = bridge()
    b.connect()
    b.action("key_down", {"key": "ctrl"}, "one")
    b.last_input = time.monotonic() - 2
    b.action("move", {"dx": 1, "dy": 0}, "two")
    assert bytes.fromhex(json.loads(d.calls[-1][2])["report"])[0] == 0


def test_mcp_initialize_tools_and_image_content():
    from wireless_kvm.mcp import Server
    b, d = bridge()
    server = Server(b)
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}})
    assert reply["result"]["protocolVersion"] == "2025-11-25"
    listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert {"screenshot", "connect", "release_all", "drag", "type_text"} <= {t["name"] for t in listed["result"]["tools"]}
    result = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "screenshot", "arguments": {}}})["result"]
    assert result["content"][0]["type"] == "image"
    assert result["content"][0]["mimeType"] == "image/jpeg"
    assert "age_upper_bound_ms" in result["content"][1]["text"]


def test_mcp_rejects_action_without_id_and_unknown_arguments():
    from wireless_kvm.mcp import Server
    b, d = bridge()
    s = Server(b)
    s.handle({"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}})
    for args in ({"dx": 1, "dy": 0}, {"dx": 1, "dy": 0, "request_id": "a", "absolute": True}):
        reply = s.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "move", "arguments": args}})
        assert reply["result"]["isError"]
    assert not d.calls


def test_current_mcp_per_request_discovery_and_tools_without_initialize():
    from wireless_kvm.mcp import Server
    b, d = bridge()
    s = Server(b)
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {},
            "io.modelcontextprotocol/clientInfo": {"name": "synthetic", "version": "1"}}
    discovery = s.handle({"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": meta}})
    assert "2026-07-28" in discovery["result"]["supportedVersions"]
    assert discovery["result"]["resultType"] == "complete"
    listed = s.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {"_meta": meta}})
    assert len(listed["result"]["tools"]) == 13
    screenshot = s.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"_meta": meta, "name": "screenshot"}})
    assert screenshot["result"]["content"][0]["type"] == "image"
    meta["io.modelcontextprotocol/protocolVersion"] = "1900-01-01"
    error = s.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {"_meta": meta}})
    assert error["error"]["code"] == -32022


def test_device_rejects_insecure_or_credential_url(tmp_path):
    from wireless_kvm.bridge import Device
    for url in ("http://localhost", "https://user:pass@localhost", "https://localhost/path"):
        with pytest.raises(ValueError):
            Device(url, tmp_path / "token", tmp_path / "cert")


def test_stdio_lifecycle_and_shutdown_release():
    import io
    import json
    from wireless_kvm.mcp import serve
    b, d = bridge()
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "connect"}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "key_down", "arguments": {"key": "ctrl", "request_id": "a"}}},
    ]
    output = io.StringIO()
    serve(b, io.BytesIO(("\n".join(map(json.dumps, requests))+"\n").encode()), output)
    responses = [json.loads(line) for line in output.getvalue().splitlines()]
    assert len(responses) == 3
    assert d.calls[-1][1] == "/release"


def test_every_action_shape_and_cleanup():
    b, d = bridge()
    b.connect()
    actions = [("key", {"key": "ctrl+shift+Escape"}), ("key_down", {"key": "shift"}),
               ("key_up", {"key": "shift"}), ("button", {"button": "left", "down": True}),
               ("button", {"button": "left", "down": False}), ("click", {}),
               ("drag", {"dx": 20, "dy": -10}), ("scroll", {"amount": -2}),
               ("type_text", {"text": "é", "layout": "fr"}), ("release_all", {})]
    for i, (name, args) in enumerate(actions):
        assert b.action(name, args, str(i))["outcome"] == "acknowledged"
    assert not b.held and not b.buttons


def test_wrong_ack_does_not_advance_or_repeat():
    b, d = bridge()
    b.connect()
    original = d.request
    def wrong_ack(method, path, body=b""):
        if path == "/command":
            d.calls.append((method, path, body))
            return {"ok": True, "seq": 999}, {}, b""
        return original(method, path, body)
    d.request = wrong_ack
    result = b.action("click", {}, "one")
    assert result["outcome"] == "unknown" and result["reports_acknowledged"] == 0
    assert sum(p == "/command" for _, p, _ in d.calls) == 1


def test_request_history_is_bounded_without_eviction():
    b, d = bridge()
    b.connect()
    b.history = {str(i): (b"", {}) for i in range(4096)}
    count = len(d.calls)
    with pytest.raises(ValueError, match="history full"):
        b.action("click", {}, "new")
    assert len(d.calls) == count


def test_cancel_stops_compound_input_without_replaying_and_closes_neutrally():
    b, d = bridge()
    b.connect()
    original = d.request
    def cancel_after_first(method, path, body=b""):
        result = original(method, path, body)
        if path == "/command":
            b.cancelled.set()
        return result
    d.request = cancel_after_first
    result = b.action("type_text", {"text": "abcdef", "layout": "us"}, "one")
    assert result["outcome"] == "unknown" and result["reports_acknowledged"] == 1
    assert sum(p == "/command" for _, p, _ in d.calls) == 1
    b.close()
    assert d.calls[-1][1] == "/release"


def test_release_all_works_without_control_session_and_with_full_history():
    b, d = bridge()
    b.history = {str(i): (b"", {}) for i in range(4096)}
    result = b.action("release_all", {}, "safety-release")
    assert result["outcome"] == "acknowledged"
    assert d.calls[-1][1] == "/release"
    assert len(b.history) == 4096


def test_uart_native_contract(tmp_path):
    import shutil
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    compiler = shutil.which("g++")
    if not compiler:
        pytest.skip("g++ unavailable")
    binary = tmp_path / "wireless.exe"
    result = subprocess.run([compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", str(root / "firmware/wireless_common"), str(root / "tests/wireless_uart.cpp"), "-o", str(binary)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    subprocess.run([str(binary)], check=True)


def test_wireless_bridge_available():
    assert importlib.util.find_spec("wireless_kvm") is not None, "Wireless bridge missing"
