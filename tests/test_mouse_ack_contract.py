"""Mouse acknowledgement checks using only the in-memory fake firmware."""

from types import SimpleNamespace
import struct

import pytest

from kvm.drivers import pockethid
from kvm.drivers.pockethid import PocketHidDriver
import kvm.link as link_module
from fake_esp32 import reply_frame
from test_link_reliability import drain, make_link, make_service


def run_action(agent, link, action):
    _, result = agent.run([action], space="norm", timeout_ms=0,
                          control_epoch=link.control_epoch)
    drain(link)
    return agent._tickets[result["ticket"]]


def test_explicit_mouse_down_is_sent_before_ticket_completes(monkeypatch):
    agent, link, device = make_service(monkeypatch)
    ticket = run_action(agent, link, {"type": "mouse_down", "x": .25, "y": .75})
    assert ticket.state == "done"
    assert device.buttons == 1
    assert device.button_events == [("press", 1, 8192, 24575)]
    run_action(agent, link, {"type": "wait", "ms": 200})
    assert device.buttons == 1
    run_action(agent, link, {"type": "mouse_up"})
    assert device.buttons == 0
    assert [event[:2] for event in device.button_events] == [("press", 1), ("release", 1)]
    assert device.clicks == []


def test_drag_press_is_sent_before_hold_and_movement(monkeypatch):
    agent, link, device = make_service(monkeypatch)
    held_states = []
    monkeypatch.setattr(link, "_hold", lambda item: held_states.append(device.buttons))
    ticket = run_action(agent, link, {"type": "drag", "from": [.25, .75],
                                     "to": [.5, .5], "steps": 1, "hold_ms": 60})
    assert ticket.state == "done"
    assert held_states[0] == 1
    assert device.button_events[0] == ("press", 1, 8192, 24575)
    assert device.buttons == 0
    assert device.clicks == []


@pytest.mark.parametrize("operation,position", [
    ("mouse_abs", {"x": .25, "y": .75}),
    ("mouse_rel", {"dx": 0, "dy": 0}),
])
@pytest.mark.parametrize("release_args", [{"full": True}, {"coalesce_click": False}])
def test_explicit_release_discards_deferred_press(operation, position, release_args):
    driver = PocketHidDriver({"verified": True})
    driver.encode(operation, **position, buttons=1)
    assert driver.pending == 1
    frames = driver.encode(operation, **position, buttons=0, **release_args)
    button_frames = [frame.data[6:-4] for frame in frames if frame.data[4] == 0x21]
    assert all(payload[1] == 0 for payload in button_frames)
    assert not any(frame.data[4] == 0x22 for frame in frames)
    assert driver.pending == driver.btn == 0


def test_full_resync_preserves_requested_held_button():
    driver = PocketHidDriver({"verified": True})
    driver.encode("mouse_abs", x=.25, y=.75, buttons=1)
    frames = driver.encode("mouse_abs", x=.25, y=.75, buttons=1, full=True)
    assert any(frame.data[4] == 0x21 and frame.data[6:-4] == b"\x01\x01" for frame in frames)
    assert driver.pending == 0
    assert driver.btn == 1


def test_quick_agent_click_remains_one_compound_click(monkeypatch):
    agent, link, device = make_service(monkeypatch)
    ticket = run_action(agent, link, {"type": "click", "x": .25, "y": .75})
    assert ticket.state == "done"
    assert device.clicks == [(8192, 24575, 1)]
    assert [event[0] for event in device.button_events] == ["click"]


def test_deferred_ui_hold_flushes_on_mouse_keepalive(monkeypatch):
    now = [1000.0]
    clock = SimpleNamespace(monotonic=lambda: now[0])
    monkeypatch.setattr(pockethid, "time", clock)
    monkeypatch.setattr(link_module, "time", clock)
    link, device = make_link()
    link.submit({"op": "ma", "x": .25, "y": .75, "buttons": 1})
    drain(link)
    assert link.driver.pending == 1
    assert device.buttons == 0
    now[0] += max(pockethid.CLICK_DEFER_S, link.timing["keepalive_ms"] / 1000) + .01
    link._process(link._take())
    drain(link)
    assert device.button_events == [("press", 1, 8192, 24575)]
    assert link.driver.pending == 0
    assert device.buttons == 1


@pytest.mark.parametrize("transition", ["pause_agent", "release_agent"])
def test_cancelled_deferred_ui_press_is_never_sent(transition):
    link, device = make_link()
    link.submit({"op": "ma", "x": .25, "y": .75, "buttons": 1})
    drain(link)
    assert link.driver.pending == 1
    getattr(link, transition)()
    drain(link)
    assert link.driver.pending == 0
    assert device.buttons == 0
    assert device.button_events == []
    assert device.clicks == []


@pytest.mark.parametrize("status", ["ERR_HID_NOT_READY", "ERR_HID_REPORT", "ERR_HID_RECOVERY"])
def test_usb_report_failure_ends_ticket_without_replaying_click(monkeypatch, status):
    agent, link, device = make_service(monkeypatch)
    handle = device.handle
    attempted_clicks = []

    def reject_click(data):
        if data[4] == 0x22:
            attempted_clicks.append(data)
            return [reply_frame(struct.unpack(">H", data[2:4])[0], data[4], status)]
        return handle(data)

    monkeypatch.setattr(device, "handle", reject_click)
    link.timing["max_retries"] = 3
    _, result = agent.run([{"type": "click", "x": .25, "y": .75},
                           {"type": "key", "keys": "a"}],
                          space="norm", timeout_ms=0, control_epoch=link.control_epoch)
    drain(link)
    ticket = agent._tickets[result["ticket"]]
    assert ticket.state == "failed"
    assert status in ticket.error
    assert len(attempted_clicks) == 1
    assert device.key_events == []
    assert device.clicks == []
    assert link.driver.pending == link.driver.btn == 0
