"""Interruptible Windows hold pacing, with no worker thread or global timer changes.

Link owns each instance for one hold. It serializes prepare/notify/close under its
condition lock, waits outside that lock, and closes only after wait has returned.
Failures disable the instance so Link can continue with an interruptible condition.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from functools import lru_cache
import math
import sys
from typing import Optional


@lru_cache(maxsize=1)
def _get_api():
    """Cache function bindings only; each hold owns its two native handles."""
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    definitions = {
        "CreateEventW": ([ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE),
        "CreateWaitableTimerExW": ([ctypes.c_void_p, wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD], wintypes.HANDLE),
        "SetEvent": ([wintypes.HANDLE], wintypes.BOOL),
        "ResetEvent": ([wintypes.HANDLE], wintypes.BOOL),
        "SetWaitableTimer": ([wintypes.HANDLE, ctypes.POINTER(ctypes.c_longlong), wintypes.LONG,
                              ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL], wintypes.BOOL),
        "WaitForMultipleObjects": ([wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
                                    wintypes.BOOL, wintypes.DWORD], wintypes.DWORD),
        "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
    }
    for name, (args, result) in definitions.items():
        function = getattr(api, name)
        function.argtypes, function.restype = args, result
    return api


class HoldTimer:
    def __init__(self) -> None:
        self._api = _get_api()
        self._event = self._timer = None
        self.usable = False
        try:
            self._event = self._api.CreateEventW(None, True, False, None)
            if not self._event:
                raise OSError("Cannot create the hold notification event")
            # HIGH_RESOLUTION; SYNCHRONIZE | TIMER_MODIFY_STATE. Handles are private.
            self._timer = self._api.CreateWaitableTimerExW(None, None, 2, 0x00100002)
            if not self._timer:
                raise OSError("Cannot create a high-resolution hold timer")
            self._handles = (wintypes.HANDLE * 2)(self._event, self._timer)
            self.usable = True
        except BaseException:
            self.close()
            raise

    def prepare(self, seconds: float) -> bool:
        """Reset notifications and arm a relative one-shot timer under Link's lock."""
        if not self.usable:
            return False
        try:
            if not self._api.ResetEvent(self._event):
                self.usable = False
                return False
            due = ctypes.c_longlong(-max(1, math.ceil(seconds * 10_000_000)))
            if not self._api.SetWaitableTimer(self._timer, ctypes.byref(due), 0, None, None, False):
                self.usable = False
        except OSError:
            self.usable = False
        return self.usable

    def wait(self) -> bool:
        """Wait outside Link's lock; a finite guard also covers failed notification."""
        if not self.usable:
            return False
        try:
            # Link arms at most 50 ms. Never wait forever if a native call fails.
            result = self._api.WaitForMultipleObjects(2, self._handles, False, 100)
            if result not in (0, 1):  # event or timer; timeout/failure disables this path
                self.usable = False
        except OSError:
            self.usable = False
        # A concurrent failed notify must not be cleared by a successful timer wake.
        return self.usable

    def notify(self) -> None:
        if self.usable:
            try:
                if not self._api.SetEvent(self._event):
                    self.usable = False
            except OSError:
                self.usable = False

    def close(self) -> None:
        """Owner calls after wait exits; attempt both handles even if one close fails."""
        self.usable = False
        for name in ("_timer", "_event"):
            handle = getattr(self, name)
            setattr(self, name, None)
            if handle:
                try:
                    self._api.CloseHandle(handle)
                except OSError:
                    pass


def create_hold_timer() -> Optional[HoldTimer]:
    if sys.platform != "win32":
        return None
    try:
        return HoldTimer()
    except (OSError, AttributeError):
        return None
