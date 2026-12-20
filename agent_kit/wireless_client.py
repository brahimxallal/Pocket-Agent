"""Compact agent client for the wireless bridge, without the browser/REST relay."""
import hashlib
import http.client
import io
import json
import math
import struct
from dataclasses import dataclass
import threading
import time
import uuid
from types import SimpleNamespace

from kvm.keys import parse_combo, text_to_steps
from kvm.observations import Observations
from wireless_kvm.bridge import Bridge, Device, FrameError
from wireless_kvm.timeline import Compiler, PROFILES
from wireless_kvm.sequence_wire import valid_report, valid_absolute, NOMINAL_REPORT_MS

from .kvm_client import LocalKVMError, Screenshot
from .observation import observation_options

# Error-only: after a download-stage frame_stale on a fresh observe, wait once so
# the single refetch samples another capture phase. Not a fix for every cadence.
STALE_REFETCH_BACKOFF_S = 0.25
IDLE_CHECK_SECONDS = 2.0
_DIAGNOSTIC_ENUMS = {"stage": ("download", "processing"), "attempt": ("fetch", "barrier", "refetch")}
_DIAGNOSTIC_NUMBERS = ("header_age_ms", "round_trip_ms", "age_upper_bound_ms", "download_bound_ms",
                       "processing_ms", "limit_ms", "bytes", "backoff_ms")


def _stale_diagnostics(error):
    """Allowlisted enums and finite non-negative numbers; never text or image data."""
    details = getattr(error, "details", None)
    if not isinstance(error, FrameError) or error.code != "frame_stale" or not isinstance(details, dict):
        return None
    safe = {key: details[key] for key, allowed in _DIAGNOSTIC_ENUMS.items()
            if isinstance(details.get(key), str) and details[key] in allowed}
    for key in _DIAGNOSTIC_NUMBERS:
        value = details.get(key)
        if type(value) in (int, float) and math.isfinite(value) and 0 <= value <= 1e9:
            safe[key] = value if type(value) is int else round(value, 2)
    return safe if "stage" in safe else None


@dataclass(frozen=True)
class Frame:
    image: object
    width: int
    height: int
    frame_id: int
    crc: str | None
    boot: str
    control_epoch: str
    source_generation: str
    received_at: float


class WirelessAgentClient:
    """One controller owns one Bridge; explicit resume acquires its session.

    Transport operations serialize, while stop controls can immediately latch
    cancellation and invalidate the epoch without waiting for network I/O.
    """

    def __init__(self, bridge, *, layout, base_url="wireless", profile=None):
        if layout not in ("us", "fr"):
            raise ValueError("Select the target keyboard layout: us or fr")
        if profile is not None and profile not in PROFILES:
            raise ValueError("Invalid session profile")
        self.profile = profile
        self._keyboard, self._buttons, self._pointer = bytes(8), 0, None
        self.bridge = bridge
        self.base_url = base_url
        self.layout = layout
        self._operation = threading.RLock()
        self._state = threading.Lock()
        self._epoch = uuid.uuid4().hex
        self._paused = True
        self._startup_pause = True
        self._killed = False
        self._owned = False
        self._boot = None
        self._capture_epoch = None
        self._capture_state = None
        self._source = None
        self._dimensions = None
        self._status_dimensions = None
        self._observations = Observations(capacity=32)
        self._requests = {}
        self._tickets = {}
        self._closed = False
        self._idle_monitor_enabled = False
        self._idle_stop = threading.Event()
        self._idle_thread = None

    @classmethod
    def from_device(cls, url, token_file, ca_file, *, layout, profile=None, pin_certificate=False,
                    tailscale_proxy=None):
        options = {"pin_certificate": True} if pin_certificate else {}
        if tailscale_proxy is not None:
            options["tailscale_proxy"] = tailscale_proxy
        client = cls(Bridge(Device(url, token_file, ca_file, **options)), layout=layout,
                     base_url=url, profile=profile)
        client._idle_monitor_enabled = True
        return client

    def _check_idle(self):
        # Reuse status and the control socket. Never delay or overlap an action,
        # capture or sequence, and never reconnect or release someone else's input.
        if not self._operation.acquire(blocking=False):
            return
        try:
            with self._state:
                if self._paused or self._closed:
                    return
            try:
                self.status(_idle=True)
            except LocalKVMError:
                pass  # status already latched Pause and invalidated the epoch.
            except Exception:
                self._stop_local()  # Never lose monitoring silently on an unexpected response.
        finally:
            self._operation.release()

    def _monitor_idle(self):
        while not self._idle_stop.wait(IDLE_CHECK_SECONDS):
            self._check_idle()

    def _start_idle_monitor(self):
        # Caller owns _operation; only one thread exists for this client.
        if self._idle_monitor_enabled and self._idle_thread is None:
            self._idle_thread = threading.Thread(target=self._monitor_idle,
                                                 name="pocket-idle-health", daemon=True)
            self._idle_thread.start()

    def _stop_local(self, *, closing=False):
        with self._state:
            if closing:
                self._closed = True
            self._epoch = uuid.uuid4().hex
            self._paused = True
            self._startup_pause = False
            self._keyboard, self._buttons, self._pointer = bytes(8), 0, None
            self.bridge.cancelled.set()
            return self._epoch

    def _state_result(self, connected=False, screen=False, reachable=None):
        with self._state:
            link_state = "up" if connected else "down"
            if reachable is None:
                link_state = "unknown"
            elif not connected and self._startup_pause and not self._killed:
                link_state = "idle"
            return {"ok": True, "backend": "wireless",
                    "agent": {"enabled": True, "paused": self._paused,
                              "startup_pause": self._startup_pause,
                              "killed": self._killed, "control_epoch": self._epoch},
                    "link": {"state": link_state, "hid": connected, "reachable": reachable,
                             "control_connected": connected if reachable is not None else None,
                             "killed": self._killed},
                    "screen": {"available": screen},
                    "typing": {"default_layout": self.layout, "layouts": ["us", "fr"]},
                    "limits": {"max_text_chars": 256},
                    "capabilities": {"observations": True,
                                     "absolute_mouse": self.bridge.absolute_pointer["ready"]}}

    def local_state(self):
        """Admission snapshot without device I/O; transport rechecks before dispatch."""
        return self._state_result()

    def status(self, *, _idle=False):
        with self._operation:
            try:
                result = self.bridge.status()
                device = result["device"]
                boot = device.get("boot_id")
                if not isinstance(boot, str) or len(boot) != 32 or any(c not in "0123456789abcdef" for c in boot):
                    raise ValueError("Missing boot identity")
                video = device.get("video", {})
                screen = isinstance(video, dict) and video.get("streaming") is True
                killed = device.get("killed") is True
                connected = result["control_connected"] and not killed
                changed = (self._boot is not None and boot != self._boot)
                capture_epoch = video.get("capture_epoch") if isinstance(video, dict) else None
                if capture_epoch is not None and (type(capture_epoch) is not int or capture_epoch < 0):
                    raise ValueError("Invalid capture epoch")
                changed = changed or (self._capture_epoch is not None and capture_epoch is not None
                                      and capture_epoch != self._capture_epoch)
                with self._state:
                    invalid = changed or (not self._paused and (not connected or killed))
                    # A late (but not stalled) frame during an idle poll need not
                    # interrupt AI reasoning. Actual observe/input still uses the
                    # strict status path and unchanged frame-age checks.
                    late_idle = _idle and isinstance(video, dict) and video.get("state") == "late"
                    invalid = invalid or (self._source is not None and not screen and not late_idle)
                    dimensions = (video.get("width"), video.get("height")) if isinstance(video, dict) else None
                    valid_dimensions = dimensions is not None and all(type(v) is int and v > 0 for v in dimensions)
                    invalid = invalid or (self._status_dimensions is not None and valid_dimensions
                                          and dimensions != self._status_dimensions)
                if invalid:
                    self._stop_local()
                with self._state:
                    if invalid:
                        self._source = None
                        self._dimensions = None
                    self._killed = killed
                    self._status_dimensions = dimensions if valid_dimensions else None
                self._boot = boot
                self._capture_epoch = capture_epoch
                self._capture_state = video.get("state") if isinstance(video, dict) else None
                return self._state_result(connected=connected, screen=screen, reachable=True)
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                self._stop_local()
                raise LocalKVMError("offline", "Wireless status unavailable; explicitly resume after recovery") from None

    def resume(self):
        epoch = self._stop_local()
        with self._operation:
            if self._closed:
                raise LocalKVMError("cancelled", "Client is closed")
            try:
                self._owned = True
                self.bridge.connect()
                with self._state:
                    self._source, self._dimensions, self._status_dimensions = None, None, None
                self._boot = self.bridge.control_boot
                self._capture_epoch = None
                status = self.status()
                if status["agent"]["killed"] or not status["link"]["hid"]:
                    raise LocalKVMError("offline", "Wireless control was not confirmed")
                with self._state:
                    if epoch != self._epoch:
                        raise LocalKVMError("paused", "Control changed during connection; observe again")
                    self._paused = False
                    self.bridge.cancelled.clear()
                self._start_idle_monitor()
                return self._state_result(connected=True, screen=status["screen"]["available"], reachable=True)
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                self._stop_local()
                raise LocalKVMError("offline", "Wireless connection unconfirmed; never replay input") from None

    def _release(self, *, closing=False):
        self._stop_local(closing=closing)
        with self._operation:
            confirmed = False
            try:
                if self._owned:
                    result = self.bridge.action("release_all", {}, uuid.uuid4().hex)
                    confirmed = result["outcome"] == "acknowledged"
            finally:
                if closing and isinstance(self.bridge.device, Device):
                    try:
                        self.bridge.device.close_video()
                    finally:
                        self.bridge.device.close_control()
            return dict(self._state_result(), physical_release_confirmed=confirmed,
                        release_requested=self._owned)

    def pause(self, reason=""):
        return self._release()

    def release(self):
        return self._release()

    def close(self):
        self._idle_stop.set()
        try:
            self._release(closing=True)
        finally:
            if self._idle_thread is not None:
                self._idle_thread.join(timeout=1)

    def _require_video(self, status):
        if not status["screen"]["available"]:
            guidance = ("; power_cycle_required: physically power-cycle the capture dongle"
                        if self._capture_state == "power_cycle_required" else "")
            raise LocalKVMError("no_screen", "Wireless video is not fresh" + guidance)

    def _check_capture_download(self, epoch):
        # The shared legacy Bridge discards optional capture headers. A second
        # status binds both observation and engine downloads to the same epoch.
        if self._capture_epoch is not None:
            after = self.status()
            if after["agent"]["control_epoch"] != epoch or not after["screen"]["available"]:
                raise LocalKVMError("stale_observation", "Capture changed during observation; explicitly resume")

    def _capture_source(self, width, height):
        source = f"{self._boot}:{width}x{height}"
        return source if self._capture_epoch is None else f"{source}:capture:{self._capture_epoch}"

    @staticmethod
    def _capture_error(error):
        reason = "capture_failed"
        if isinstance(error, FrameError) and error.code in ("frame_stale", "frame_reused", "frame_invalid"):
            reason = error.code
        elif isinstance(error, TimeoutError):
            reason = "capture_timeout"
        elif (isinstance(error, (ConnectionError, http.client.HTTPException))
              or isinstance(error, OSError) and error.errno is not None):
            reason = "capture_transport"
        body, stage = {"capture_reason": reason}, ""
        diagnostics = _stale_diagnostics(error)
        if diagnostics is not None:
            body["capture_diagnostics"] = diagnostics
            stage = f" ({diagnostics['stage']} stage)"
        return LocalKVMError("no_screen", f"Wireless capture failed: {reason}{stage}; no image returned",
                             body=body)

    def _stale_backoff(self, epoch):
        """Interruptible error-only wait; False once control changes or the client closes."""
        deadline = time.monotonic() + STALE_REFETCH_BACKOFF_S
        while True:
            with self._state:
                if epoch != self._epoch or self._closed:
                    return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return True
            time.sleep(min(remaining, 0.025))

    @staticmethod
    def _processing_details(frame, age):
        bound = frame["age_upper_bound_ms"]
        return {"stage": "processing", "age_upper_bound_ms": round(age, 2), "download_bound_ms": bound,
                "processing_ms": round(age - bound, 2), "limit_ms": 3000}

    def _check_capture_current(self, epoch):
        with self._state:
            if self._closed or epoch != self._epoch:
                raise LocalKVMError("stale_control", "Control changed before capture")

    def _tailnet_capture_phase(self, epoch):
        device = self.bridge.device
        if (not isinstance(device, Device) or not getattr(device, "proxy", None)
                or not self.bridge.features.get("frame_meta") or self._capture_epoch is None):
            return None

        self._check_capture_current(epoch)
        with self.bridge.lock:
            device.prepare_video()  # TLS setup is not frame age or scheduling time.
        self._check_capture_current(epoch)
        deadline, hint = time.monotonic() + 1, None
        for _ in range(8):
            self._check_capture_current(epoch)
            started = time.monotonic()
            if started >= deadline:
                break
            try:
                with self.bridge.lock:
                    meta = device.video_metadata()
                    old_boot, old_frame = self.bridge.frame_boot, self.bridge.last_frame
            except ConnectionError:
                # An idle video socket may have been closed by the peer. Preserve
                # the normal frame GET/reconnect path and its unchanged age guard.
                self._check_capture_current(epoch)
                return None
            elapsed = (time.monotonic() - started) * 1000
            self._check_capture_current(epoch)
            if not isinstance(meta, dict):
                raise ValueError("Invalid capture metadata")
            if (meta.get("boot_id") != self._boot or type(meta.get("capture_epoch")) is not int
                    or meta["capture_epoch"] != self._capture_epoch):
                with self._state:
                    self._source = self._dimensions = None
                self._stop_local()
                raise LocalKVMError("stale_observation", "Capture source changed before download")
            limits = {"id": (1, 2**64-1), "age_ms": (0, 500), "interval_ms": (0, 2000)}
            if any(
                    type(meta.get(key)) is not int or not low <= meta[key] <= high
                    for key, (low, high) in limits.items()):
                raise ValueError("Invalid capture metadata")
            watermark = old_frame if old_boot == meta["boot_id"] else 0
            hint = meta
            if meta["id"] > watermark and meta["age_ms"] + elapsed <= 65:
                return meta
            if elapsed >= 65:
                # Scheduling cannot meet its target at this RTT. The image GET
                # still enforces freshness, generation and input barriers.
                return hint
            if time.monotonic() >= deadline:
                break
            delay = max(.01, min(.25, (meta["interval_ms"] - meta["age_ms"] - elapsed) / 1000))
            until = min(deadline, time.monotonic() + delay)
            while True:
                # A pre-existing Pause permits reading; a new one changes epoch.
                self._check_capture_current(epoch)
                remaining = until - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(.025, remaining))
        # Missing the scheduling window does not establish that an image is stale.
        return hint

    def _capture_frame(self, epoch, *, refetch=False, **options):
        def candidate():
            hint = self._tailnet_capture_phase(epoch)
            self._check_capture_current(epoch)
            frame = self.bridge.screenshot(**options)
            if hint is not None and frame.get("boot_id") == hint["boot_id"] and frame["frame_id"] < hint["id"]:
                raise FrameError("frame_invalid", "Downloaded frame predates capture metadata")
            return frame

        try:
            return candidate()
        except FrameError as exc:
            if not refetch or exc.code != "frame_stale" or exc.details.get("stage") != "download":
                raise
            if not self._stale_backoff(epoch):
                raise LocalKVMError("stale_control", "Control changed during capture") from None
            try:  # Reuse the watermark and the input barrier; send no input.
                return candidate()
            except FrameError as again:
                if again.code == "frame_stale":
                    again.details.update(attempt="refetch", backoff_ms=round(STALE_REFETCH_BACKOFF_S * 1000))
                raise

    def screenshot(self, *, max_width=1280, quality=.85, format="png", grid=False,
                   roi=None, fresh=True):
        from PIL import Image, ImageDraw
        options = dict(max_width=max_width, quality=quality, format=format, grid=grid)
        if roi is not None:
            options["roi"] = roi
        observation_options(options)
        with self._operation:
            if self._closed:
                raise LocalKVMError("cancelled", "Client is closed")
            status = self.status()
            epoch = status["agent"]["control_epoch"]
            self._require_video(status)
            try:
                # Sample and discard the current frame, then require a newer one.
                # A merely newer-than-last-observe frame may predate the action.
                if fresh:
                    self.bridge.discard_frame()
                frame = self._capture_frame(epoch, raw=True, refetch=fresh)
                received = time.monotonic()
                self._check_capture_download(epoch)
                if frame.get("boot_id") != self._boot:
                    self._stop_local()
                    raise LocalKVMError("stale_observation", "Capture boot changed; observe again")
                data = frame["data"]
                with Image.open(io.BytesIO(data)) as source:
                    try:
                        width, height = source.size
                        if width > 8192 or height > 8192 or width * height > 16_777_216:
                            raise ValueError("Image exceeds size limit")
                        crop = tuple(roi) if roi is not None else (0, 0, width, height)
                        x, y, w, h = crop
                        if x + w > width or y + h > height:
                            raise ValueError("ROI exceeds image")
                        rgb = source.convert("RGB")
                        try:
                            image = rgb.crop((x, y, x + w, y + h))
                        finally:
                            rgb.close()
                    finally:
                        source.close()
                try:
                    if image.width > max_width:
                        resized = image.resize((max_width, max(1, round(image.height * max_width / image.width))), Image.Resampling.LANCZOS)
                        image.close()
                        image = resized
                    if grid:
                        draw = ImageDraw.Draw(image)
                        for n in range(1, 10):
                            draw.line((image.width*n//10, 0, image.width*n//10, image.height), fill="gray")
                            draw.line((0, image.height*n//10, image.width, image.height*n//10), fill="gray")
                    image_w, image_h = image.width, image.height
                    output = io.BytesIO()
                    image.save(output, format="PNG" if format == "png" else "JPEG",
                               **({"quality": round(quality * 100)} if format == "jpeg" else {}))
                finally:
                    image.close()
                source_id = self._capture_source(width, height)
                with self._state:
                    changed_source = self._source is not None and self._source != source_id
                if changed_source:
                    self._stop_local()
                    with self._state:
                        self._source = source_id
                        self._dimensions = (width, height)
                    raise LocalKVMError("stale_observation", "Capture geometry changed; explicitly resume and observe")
                with self._state:
                    self._source, self._dimensions = source_id, (width, height)
                age = frame["age_upper_bound_ms"] + (time.monotonic() - received) * 1000
                if age >= 3000:
                    raise FrameError("frame_stale", "Image expired during processing",
                                     self._processing_details(frame, age))
                with self._state:
                    if epoch != self._epoch:
                        raise LocalKVMError("stale_control", "Control changed during observation")
                    record = self._observations.add(SimpleNamespace(roi=crop, screen_w=width, screen_h=height,
                        at=time.monotonic(), image_w=image_w, image_h=image_h,
                        metadata={"freshness": "fresh", "source_age_ms": age}), source_id, epoch)
                return Screenshot(output.getvalue(), "image/png" if format == "png" else "image/jpeg",
                    image_w, image_h, width, height, 0, observation_id=record.id,
                    control_epoch=epoch, source_generation=source_id,
                    crop_x=x, crop_y=y, crop_w=w, crop_h=h, freshness="fresh",
                    source_age_ms=age, source_seq=frame["frame_id"],
                    source_mode="wireless", source_age_basis="device_callback_plus_round_trip")
            except LocalKVMError:
                raise
            except (OSError, ValueError, KeyError, http.client.HTTPException, Image.DecompressionBombError) as exc:
                raise self._capture_error(exc) from None

    def compiler(self, profile, *, seed=None):
        with self._state:
            return Compiler(profile, layout=self.layout, seed=seed, keyboard=self._keyboard,
                            buttons=self._buttons, pointer=self._pointer,
                            report_ms=getattr(self.bridge, "link_report_ms", 0))

    def _track_timeline(self, steps, keyboard, buttons):
        # Caller holds _state and has checked the execution epoch.
        self._keyboard, self._buttons = keyboard, buttons
        for step in steps:
            if step.op == "absolute":
                x, y = struct.unpack(">HH", step.report[:4])
                self._pointer = (x / 32767, y / 32767)

    def execute(self, steps, *, control_epoch, request_id, final_keyboard, final_buttons):
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 256:
            raise LocalKVMError("bad_request", "A unique request_id is required")
        try:
            steps = tuple(steps)
            for step in steps:
                if (step.op not in ("relative", "absolute") or not isinstance(step.report, bytes)
                        or type(step.delay_ms) is not int or not 0 <= step.delay_ms <= 10000
                        or not (valid_report(step.report) if step.op == "relative" else valid_absolute(step.report))):
                    raise ValueError("Invalid step")
            if (not isinstance(final_keyboard, bytes) or len(final_keyboard) != 8
                    or type(final_buttons) is not int or not 0 <= final_buttons <= 7
                    or not valid_report(final_keyboard + bytes([final_buttons, 0, 0, 0]))):
                raise ValueError("Invalid final state")
            digest = hashlib.sha256(json.dumps([control_epoch, final_keyboard.hex(), final_buttons,
                [(s.op, s.report.hex(), s.delay_ms) for s in steps]], allow_nan=False).encode()).digest()
        except (TypeError, ValueError, AttributeError):
            raise LocalKVMError("bad_request", "Invalid timeline; nothing was sent") from None
        with self._operation:
            if request_id in self._requests:
                previous, result = self._requests[request_id]
                if previous != digest:
                    raise LocalKVMError("conflict", "Request ID belongs to a different action")
                return dict(result)
            if len(self._requests) >= 4096 or len(self.bridge.history) >= 4096:
                raise LocalKVMError("capacity", "Request history full; restart without replaying input")
            with self._state:
                if self._paused or self._closed or self.bridge.cancelled.is_set():
                    raise LocalKVMError("paused", "Explicitly resume before input")
            self.status()
            with self._state:
                if self._paused or self._closed or self.bridge.cancelled.is_set():
                    raise LocalKVMError("paused", "Explicitly resume before input")
                if control_epoch != self._epoch:
                    raise LocalKVMError("stale_control", "Control changed; do not replay input")
                expired_hold = ((any(self._keyboard) or self._buttons)
                                and time.monotonic() - self.bridge.last_input >= 1.3)
            if expired_hold:
                self._stop_local()
                raise LocalKVMError("input_continuity_unknown", "Held input may have expired; explicitly resume")
            ticket = len(self._tickets) + 1
            result = {"ok": False, "status": "failed", "ticket": ticket, "request_id": request_id,
                      "outcome_known": False, "input_acknowledged": False,
                      "application_verified": False, "retryable": False, "reports_acknowledged": 0}
            self._requests[request_id] = digest, result
            self._tickets[ticket] = result
            try:
                outcome = self.bridge.run_steps(steps, uuid.uuid4().hex,
                    keyboard=final_keyboard, buttons=final_buttons)
                for field in ("reports_acknowledged", "transport", "request_count", "round_trips_ms",
                              "physical_release_confirmed"):
                    if field in outcome:
                        result[field] = outcome[field]
                result["release_requested"] = "physical_release_confirmed" in outcome
                if outcome.get("outcome") != "acknowledged":
                    raise ValueError("Unconfirmed input")
                with self._state:
                    if control_epoch != self._epoch or self._paused or self.bridge.cancelled.is_set():
                        raise ValueError("Interrupted")
                    self._track_timeline(steps, final_keyboard, final_buttons)
                result.update(ok=True, status="done", outcome_known=True, input_acknowledged=True)
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                self._stop_local()
            return dict(result)

    def frame(self, *, after_input=True, min_input_age_ms=None):
        from PIL import Image
        with self._operation:
            if self._closed:
                raise LocalKVMError("cancelled", "Client is closed")
            before = self._epoch
            status = self.status()
            epoch = status["agent"]["control_epoch"]
            if epoch != before:
                raise LocalKVMError("stale_observation", "Control or capture source changed")
            self._require_video(status)
            try:
                barrier = min_input_age_ms if min_input_age_ms is not None else (0 if after_input else None)
                fresh = self._capture_frame(epoch, raw=True, min_input_age_ms=barrier,
                                            refetch=bool(self.bridge.features.get("frame_meta")))
                received = time.monotonic()
                self._check_capture_download(epoch)
                if fresh.get("boot_id") != self._boot:
                    self._stop_local()
                    raise LocalKVMError("stale_observation", "Capture boot changed")
                with Image.open(io.BytesIO(fresh["data"])) as source:
                    width, height = source.size
                    if width > 8192 or height > 8192 or width * height > 16_777_216:
                        raise ValueError("Image exceeds size limit")
                    image = source.convert("RGB")
                source_id = self._capture_source(width, height)
                with self._state:
                    changed_source = self._source is not None and self._source != source_id
                if changed_source:
                    image.close()
                    self._stop_local()
                    with self._state:
                        self._source, self._dimensions = source_id, (width, height)
                    raise LocalKVMError("stale_observation", "Capture geometry changed; explicitly resume")
                with self._state:
                    self._source, self._dimensions = source_id, (width, height)
                age = fresh["age_upper_bound_ms"] + (time.monotonic() - received) * 1000
                if age >= 3000:
                    image.close()
                    raise FrameError("frame_stale", "Image expired", self._processing_details(fresh, age))
                with self._state:
                    if epoch != self._epoch:
                        image.close()
                        raise LocalKVMError("stale_control", "Control changed during capture")
                return Frame(image, width, height, fresh["frame_id"], fresh.get("crc"),
                             fresh["boot_id"], epoch, source_id, received)
            except LocalKVMError:
                raise
            except (OSError, ValueError, KeyError, http.client.HTTPException, Image.DecompressionBombError) as exc:
                raise self._capture_error(exc) from None

    def frame_meta(self):
        with self._operation:
            if self._closed:
                raise LocalKVMError("cancelled", "Client is closed")
            try:
                result = self.bridge.frame_meta()
                if result is not None and result.get("boot_id") != self._boot:
                    self._stop_local()
                    raise LocalKVMError("stale_observation", "Capture boot changed")
                if result is not None and "capture_epoch" in result:
                    capture_epoch = result["capture_epoch"]
                    valid = type(capture_epoch) is int and capture_epoch >= 0
                    if not valid or (self._capture_epoch is not None and capture_epoch != self._capture_epoch):
                        with self._state:
                            self._source, self._dimensions = None, None
                        self._stop_local()
                        raise LocalKVMError("stale_observation", "Capture metadata epoch changed or is invalid")
                    self._capture_epoch = capture_epoch
                return result
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                raise LocalKVMError("no_screen", "Frame metadata unavailable") from None

    def _compile_action(self, name, operations):
        compiler = self.compiler(self.profile)
        steps = []
        if name == "double_click":
            args = operations[0][1]
            steps = compiler.click(args["x"], args["y"], button=args["button"], count=2)
            return compiler, steps
        for op, args in operations:
            if op == "move_absolute":
                steps.extend(compiler.move(args["x"], args["y"]))
            elif op == "click_absolute":
                steps.extend(compiler.click(args["x"], args["y"], button=args["button"]))
            elif op == "drag_absolute":
                steps.extend(compiler.drag(args["x1"], args["y1"], args["x2"], args["y2"], button=args["button"]))
            elif op == "scroll":
                steps.extend(compiler.scroll(args["amount"]))
            elif op == "key":
                steps.extend(compiler.key(args["key"]))
            elif op == "type_text":
                compiler.layout = args["layout"]  # preserve the existing per-act layout option
                steps.extend(compiler.text(args["text"]))
        return compiler, steps

    def _perform(self, name, payload, operations, context):
        request_id = context.get("request_id")
        if not isinstance(request_id, str) or not 1 <= len(request_id) <= 256:
            raise LocalKVMError("bad_request", "A unique request_id is required")
        digest = hashlib.sha256(json.dumps([name, payload, context], sort_keys=True, allow_nan=False).encode()).digest()
        with self._operation:
            if request_id in self._requests:
                previous, result = self._requests[request_id]
                if previous != digest:
                    raise LocalKVMError("conflict", "Request ID belongs to a different action")
                return dict(result)
            if len(self._requests) >= 4096:
                raise LocalKVMError("capacity", "Request history full; restart without replaying input")
            if len(self.bridge.history) + len(operations) > 4096:
                raise LocalKVMError("capacity", "Wireless history full; restart without replaying input")
            self.status()
            with self._state:
                if self._paused or self._closed or self.bridge.cancelled.is_set():
                    raise LocalKVMError("paused", "Explicitly resume, then observe before input")
                epoch = self._epoch
                if context.get("control_epoch") != epoch:
                    raise LocalKVMError("stale_control", "Control changed; observe again")
                try:
                    self._observations.get(context.get("observation_id"), self._source, epoch)
                except ValueError:
                    raise LocalKVMError("stale_observation", "Observation expired or invalidated; observe again") from None
            if any(op in ("move_absolute", "click_absolute", "drag_absolute") for op, _ in operations):
                if not self.bridge.absolute_pointer["ready"]:
                    raise LocalKVMError("unsupported", "Absolute pointing requires negotiated support from both boards")
            # Validate the full compound action before transmitting its first report.
            try:
                for op, args in operations:
                    self.bridge._plan(op, args)
                compiler, steps = self._compile_action(name, operations) if self.profile is not None else (None, None)
            except ValueError:
                raise LocalKVMError("bad_request", "Invalid wireless action; nothing was sent") from None
            ticket = len(self._tickets) + 1
            result = {"ok": False, "status": "failed", "ticket": ticket, "request_id": request_id,
                      "outcome_known": False, "input_acknowledged": False,
                      "application_verified": False, "retryable": False, "reports_acknowledged": 0}
            self._requests[request_id] = digest, result
            self._tickets[ticket] = result
            started = time.monotonic()
            dispatched = False
            bridge_released = False
            try:
                if compiler is not None:
                    nominal_ms = sum(step.delay_ms + NOMINAL_REPORT_MS for step in steps)
                    outcome = self.bridge.run_steps(steps, uuid.uuid4().hex,
                                                    deadline=started + max(30, nominal_ms / 1000 + 5),
                                                    keyboard=compiler.keyboard, buttons=compiler.buttons)
                    result["reports_acknowledged"] = outcome.get("reports_acknowledged", 0)
                    if outcome.get("outcome") != "acknowledged":
                        raise ValueError("Unknown input")
                else:
                    for op, args in operations:
                        with self._state:
                            if self._epoch != epoch or self._paused or time.monotonic() - started >= 30:
                                raise ValueError("Interrupted")
                        outcome = self.bridge.action(op, args, uuid.uuid4().hex, deadline=started + 30)
                        dispatched = True
                        result["reports_acknowledged"] += outcome.get("reports_acknowledged", 0)
                        if outcome["outcome"] != "acknowledged":
                            bridge_released = "physical_release_confirmed" in outcome
                            raise ValueError("Unknown input")
                with self._state:
                    if epoch != self._epoch or self.bridge.cancelled.is_set():
                        raise ValueError("Interrupted")
                if compiler is not None:
                    with self._state:
                        if epoch != self._epoch or self._paused:
                            raise ValueError("Interrupted")
                        self._track_timeline(steps, compiler.keyboard, compiler.buttons)
                result.update(ok=True, status="done", outcome_known=True, input_acknowledged=True)
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                self._stop_local()
                if compiler is None and dispatched and not bridge_released:
                    try:
                        self.bridge.action("release_all", {}, uuid.uuid4().hex)
                    except (OSError, ValueError, KeyError, http.client.HTTPException):
                        pass
            return dict(result)

    @staticmethod
    def _point(x, y, space):
        if space != "norm" or any(type(v) not in (float, int) or not math.isfinite(v) or not 0 <= v <= 1 for v in (x, y)):
            raise LocalKVMError("bad_request", "Wireless compact points must be normalized to 0..1")
        return {"x": x, "y": y}

    def move(self, x, y, *, space="norm", **context):
        point = self._point(x, y, space)
        return self._perform("move", point, [("move_absolute", point)], context)

    def click(self, x, y, *, button="left", space="norm", **context):
        args = dict(self._point(x, y, space), button=button)
        return self._perform("click", args, [("click_absolute", args)], context)

    def double_click(self, x, y, *, button="left", space="norm", **context):
        args = dict(self._point(x, y, space), button=button)
        return self._perform("double_click", args,
                             [("click_absolute", args), ("click", {"button": button})], context)

    def drag(self, x1, y1, x2, y2, *, button="left", space="norm", **context):
        start, end = self._point(x1, y1, space), self._point(x2, y2, space)
        args = {"x1": start["x"], "y1": start["y"], "x2": end["x"], "y2": end["y"], "button": button}
        return self._perform("drag", args, [("drag_absolute", args)], context)

    def scroll(self, direction="down", amount=3, *, x=None, y=None, space="norm", **context):
        if direction not in ("up", "down") or type(amount) is not int or not 1 <= amount <= 20:
            raise LocalKVMError("bad_request", "Invalid scroll direction or amount")
        operations = []
        if x is not None or y is not None:
            operations.append(("move_absolute", self._point(x, y, space)))
        operations.append(("scroll", {"amount": amount if direction == "up" else -amount}))
        return self._perform("scroll", [direction, amount, x, y], operations, context)

    def key(self, keys, **context):
        if isinstance(keys, (list, tuple)) and all(isinstance(k, str) for k in keys):
            keys = "+".join(keys)
        try:
            parse_combo(keys)
        except (ValueError, TypeError, AttributeError):
            raise LocalKVMError("bad_request", "Invalid key combination") from None
        return self._perform("key", keys, [("key", {"key": keys})], context)

    def type_text(self, text, *, layout=None, **context):
        layout = layout or self.layout
        if not isinstance(text, str) or not 1 <= len(text) <= 256 or layout not in ("us", "fr"):
            raise LocalKVMError("bad_request", "Invalid text or keyboard layout")
        _, skipped, _ = text_to_steps(text, layout, "normal")
        if skipped:
            raise LocalKVMError("bad_request", "Unsupported characters; nothing was sent")
        operations = [("type_text", {"text": text, "layout": layout})]
        return self._perform("type_text", [text, layout], operations, context)

    def request_status(self, request_id):
        with self._operation:
            entry = self._requests.get(request_id)
            if entry is None:
                raise LocalKVMError("not_found", "Unknown request; never replay input")
            return dict(entry[1])

    def ticket(self, ticket_id):
        with self._operation:
            if ticket_id not in self._tickets:
                raise LocalKVMError("not_found", "Unknown ticket; never replay input")
            return dict(self._tickets[ticket_id])
