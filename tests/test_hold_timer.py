"""Native pacing resources and failures; no transport, config or target input."""

import importlib
import importlib.util
import sys
from types import SimpleNamespace

import pytest


@pytest.fixture
def timer_module():
    assert importlib.util.find_spec("kvm.hold_timer") is not None, "Native hold timer is missing"
    return importlib.import_module("kvm.hold_timer")


class FakeAPI:
    def __init__(self):
        self.failures = {}
        self.calls = []
        self.due = None
        self.on_wait = None

    def call(self, name, args, result=1):
        self.calls.append((name, args))
        failure = self.failures.get(name)
        if isinstance(failure, BaseException):
            raise failure
        return result if failure is None else failure

    def CreateEventW(self, *args):
        return self.call("create_event", args, 101)

    def CreateWaitableTimerExW(self, *args):
        return self.call("create_timer", args, 202)

    def ResetEvent(self, *args):
        return self.call("reset", args)

    def SetEvent(self, *args):
        return self.call("notify", args)

    def SetWaitableTimer(self, handle, due, *args):
        self.due = due._obj.value
        return self.call("arm", (handle, self.due) + args)

    def WaitForMultipleObjects(self, count, handles, wait_all, timeout):
        if self.on_wait is not None:
            self.on_wait()
        return self.call("wait", (count, list(handles), wait_all, timeout), 1)

    def CloseHandle(self, handle):
        return self.call("close", (handle,))


@pytest.fixture
def native(timer_module, monkeypatch):
    api = FakeAPI()
    monkeypatch.setattr(timer_module, "_get_api", lambda: api)
    monkeypatch.setattr(timer_module, "sys", SimpleNamespace(platform="win32"))
    return timer_module, api


def test_non_windows_uses_condition_fallback(timer_module, monkeypatch):
    monkeypatch.setattr(timer_module, "sys", SimpleNamespace(platform="linux"))

    def forbidden_load():
        pytest.fail("Non-Windows fallback must not load Windows functions")

    monkeypatch.setattr(timer_module, "_get_api", forbidden_load)
    assert timer_module.create_hold_timer() is None


@pytest.mark.parametrize("error", [OSError("load failed"), AttributeError("API unavailable")])
def test_unavailable_native_api_uses_condition_fallback(native, monkeypatch, error):
    module, _ = native

    def fail_load():
        raise error

    monkeypatch.setattr(module, "_get_api", fail_load)
    assert module.create_hold_timer() is None


@pytest.mark.parametrize("operation,closed", [("create_event", []), ("create_timer", [101])])
@pytest.mark.parametrize("failure", [0, OSError("create failed")])
def test_creation_failure_closes_partial_resources(native, operation, closed, failure):
    module, api = native
    api.failures[operation] = failure
    assert module.create_hold_timer() is None
    assert [args[0] for name, args in api.calls if name == "close"] == closed


def test_timer_is_private_high_resolution_and_relative(native):
    module, api = native
    timer = module.create_hold_timer()
    try:
        assert timer.usable
        assert api.calls == [
            ("create_event", (None, True, False, None)),
            ("create_timer", (None, None, 2, 0x00100002)),
        ]
        assert timer.prepare(.00400001)
        assert api.due == -40001  # Round up in 100 ns units: do not shorten a hold.
        assert api.calls[-2][0] == "reset"
        assert api.calls[-1] == ("arm", (202, -40001, 0, None, None, False))
    finally:
        timer.close()


@pytest.mark.parametrize("result", [0, 1])
def test_wait_accepts_event_or_timer_and_always_has_guard(native, result):
    module, api = native
    timer = module.create_hold_timer()
    try:
        assert timer.prepare(.05)
        api.failures["wait"] = result
        assert timer.wait()
        assert api.calls[-1] == ("wait", (2, [101, 202], False, 100))
    finally:
        timer.close()


@pytest.mark.parametrize("operation", ["reset", "arm", "notify", "wait"])
@pytest.mark.parametrize("raised", [False, True])
def test_native_failure_disables_without_closing_waited_handles(native, operation, raised):
    module, api = native
    timer = module.create_hold_timer()
    try:
        assert timer.prepare(.004)
        api.failures[operation] = OSError("native failure") if raised else (0xFFFFFFFF if operation == "wait" else 0)
        if operation in ("reset", "arm"):
            assert timer.prepare(.004) is False
        elif operation == "notify":
            assert timer.notify() is None
        else:
            assert timer.wait() is False
        assert timer.usable is False
        assert not any(name == "close" for name, _ in api.calls)
        count = len(api.calls)
        assert timer.prepare(.004) is False
        assert timer.wait() is False
        assert timer.notify() is None
        assert len(api.calls) == count
    finally:
        timer.close()
    assert [args[0] for name, args in api.calls if name == "close"] == [202, 101]


def test_wait_guard_timeout_disables_native_path(native):
    module, api = native
    timer = module.create_hold_timer()
    try:
        assert timer.prepare(.05)
        api.failures["wait"] = 258
        assert timer.wait() is False
        assert timer.usable is False
    finally:
        timer.close()


def test_wait_success_does_not_clear_concurrent_notify_failure(native):
    module, api = native
    timer = module.create_hold_timer()
    try:
        assert timer.prepare(.05)
        api.failures["notify"] = 0
        api.on_wait = timer.notify
        assert timer.wait() is False
        assert timer.usable is False
    finally:
        timer.close()


@pytest.mark.parametrize("failure", [0, OSError("close failed")])
def test_close_attempts_both_handles_and_is_idempotent(native, failure):
    module, api = native
    timer = module.create_hold_timer()
    api.failures["close"] = failure
    assert timer.close() is None
    assert timer.close() is None
    assert timer.usable is False
    assert [args[0] for name, args in api.calls if name == "close"] == [202, 101]
    assert timer.prepare(.004) is False
    assert timer.wait() is False
    assert timer.notify() is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows waitable timer")
def test_real_native_timer_and_latched_notification():
    assert importlib.util.find_spec("kvm.hold_timer") is not None, "Native hold timer is missing"
    timer_module = importlib.import_module("kvm.hold_timer")
    timer = timer_module.create_hold_timer()
    if timer is None:
        pytest.skip("Native high-resolution timer unavailable; condition fallback is covered separately")
    try:
        assert timer.prepare(.001)
        assert timer.wait()
        assert timer.prepare(1)
        timer.notify()  # Notification before entering WaitForMultipleObjects must persist.
        assert timer.wait()
    finally:
        timer.close()
    assert timer.usable is False
