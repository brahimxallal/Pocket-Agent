"""Deterministic in-process v3 peer. No sockets, threads, sleep or hardware."""
import copy
import io
import json
import time
import zlib
from urllib.parse import parse_qs, urlsplit

from PIL import Image

from wireless_kvm.sequence_wire import (OP_REPORT, holds_input, valid_absolute,
                                       valid_report, validate_sequence)


class FakeDeviceV3:
    def __init__(self, *, clock=None, running_polls=0, fail_at=None, lost_response_once=False,
                 report_ms=None, advance=None):
        self.clock = clock or time.monotonic
        self.report_ms, self.advance = report_ms, advance
        self.running_polls, self.fail_at = running_polls, fail_at
        self.lost_response_once = lost_response_once
        self.absolute, self.active = True, False
        self.session, self.boot = "a" * 32, "b" * 32
        self.features = {"sequence": 1, "frame_meta": 1, "uart_retry": 1}
        self.calls, self.reports = [], []
        self.keyboard, self.buttons = bytes(8), 0
        self.seq, self.retained, self.last_payload = 0, None, None
        self.input_at, self.frame_id = None, 1
        self.capture_epoch = None  # Missing extension models deployed older firmware.
        self.video = {"width": 320, "height": 180, "streaming": True}
        self._steps, self._remaining_polls = (), 0
        stream = io.BytesIO()
        Image.new("RGB", (320, 180), "white").save(stream, "JPEG")
        self.image = stream.getvalue()

    def _age(self):
        return -1 if self.input_at is None else max(0, round((self.clock() - self.input_at) * 1000))

    def _status(self):
        return {"api": 3, "features": self.features.copy(), "uart_baud": 38400,
                "boot_id": self.boot, "input_age_ms": self._age(), "control_connected": self.active,
                "video": dict(self.video, **({"capture_epoch": self.capture_epoch}
                                            if self.capture_epoch is not None else {})),
                "absolute_pointer": {"revision": 1, "capture": True, "promicro": self.absolute,
                                     "ready": self.absolute, "reason": "ready" if self.absolute else "legacy_promicro"}}

    def _metadata(self):
        crc = f"{zlib.crc32(self.image):08x}"
        return {**({"capture_epoch": self.capture_epoch} if self.capture_epoch is not None else {}),
                "boot_id": self.boot, "id": self.frame_id, "age_ms": 0, "size": len(self.image),
                "crc": crc, "stable": self.frame_id, "input_age_ms": self._age(), "interval_ms": 33,
                "history": [[self.frame_id, len(self.image), crc, 0]]}

    def _apply(self, op, report):
        self.reports.append((op, report))
        if op == OP_REPORT:
            self.keyboard, self.buttons = report[:8], report[8]
        self.input_at = self.clock()

    def _finish(self):
        for index, step in enumerate(self._steps):
            if self.fail_at == index:
                self.retained.update(state="failed", released=True, reason="uart_timeout", uart_status=1)
                self.keyboard, self.buttons = bytes(8), 0
                break
            self._apply(step.op, step.report)
            self.retained["completed"] += 1
        else:
            self.retained["state"] = "done"
        self.retained.update(elapsed_ms=round((self.clock() - self._started) * 1000),
                             input_age_ms=self._age(), frame_id=self.frame_id)

    def _progress(self, wait_ms):
        total = sum(self.report_ms + s.delay_ms for s in self._steps)
        elapsed = max(0, (self.clock() - self._started) * 1000)
        budget = max(0, min(250, wait_ms, total - elapsed))
        self.advance(budget / 1000)
        elapsed = max(0, (self.clock() - self._started) * 1000)
        ack_at = 0
        for index, step in enumerate(self._steps):
            ack_at += self.report_ms
            if index >= self.retained["completed"] and elapsed + 1e-7 >= ack_at:
                self._apply(step.op, step.report)
                self.input_at = self._started + ack_at / 1000
                self.retained["completed"] += 1
            ack_at += step.delay_ms
        if elapsed + 1e-7 >= total:
            self.retained["state"] = "done"
        self.retained.update(elapsed_ms=round(elapsed), input_age_ms=self._age())

    def _expire_lease(self):
        if (self.retained and self.retained["state"] == "running"
                and self.clock() - self._lease_at >= 2.5):
            self.retained.update(state="cancelled", released=True, reason="lease")
            self.keyboard, self.buttons = bytes(8), 0

    def request(self, method, path, body=b""):
        self._expire_lease()
        self.calls.append((method, path, body))
        parsed = urlsplit(path)
        route, query = parsed.path, parse_qs(parsed.query)
        if route == "/connect":
            self.active, self.seq, self.retained, self.last_payload = True, 0, None, None
            self.keyboard, self.buttons = bytes(8), 0
            result = dict(self._status(), session=self.session, watchdog_ms=1500)
        elif route == "/status":
            result = self._status()
        elif route == "/release":
            self.keyboard, self.buttons = bytes(8), 0
            if self.retained and self.retained["state"] == "running":
                self.retained.update(state="cancelled", released=True, reason="release")
            result = {"ok": True}
        elif route == "/frames":
            result = self._metadata()
        elif route == "/frame":
            barrier = int(query.get("min_input_age_ms", [0])[0])
            if not 0 <= barrier <= 2000:
                raise ValueError("HTTP 400 barrier")
            if self.input_at is not None and self._age() < barrier:
                raise ValueError("HTTP 503 frame barrier")
            self.frame_id = max(self.frame_id + 1, int(query.get("after", [0])[0]) + 1)
            meta = self._metadata()
            return None, {"x-frame-id": str(self.frame_id), "x-boot-id": self.boot,
                          **({"x-capture-epoch": str(self.capture_epoch)} if self.capture_epoch is not None else {}),
                          "x-frame-age-ms": "0", "x-frame-crc": meta["crc"],
                          "x-frame-stable": str(meta["stable"]), "x-input-age-ms": str(self._age())}, self.image
        elif route == "/sequence" and method == "GET":
            seq = int(query.get("seq", [0])[0])
            if not self.retained or seq != self.retained["seq"]:
                raise ValueError("HTTP 404 unknown sequence")
            if self.retained["state"] == "running":
                self._lease_at = self.clock()
                if self.report_ms is not None:
                    self._progress(int(query.get("wait_ms", [0])[0]))
                elif self._remaining_polls:
                    self._remaining_polls -= 1
                else:
                    self._finish()
            result = self.retained
        elif route == "/sequence":
            decoded = validate_sequence(body, initially_held=holds_input(self.keyboard + bytes([self.buttons, 0, 0, 0])))
            if decoded.code != "ok":
                raise ValueError("HTTP 400 " + decoded.code)
            if not self.active or decoded.session != self.session:
                raise ValueError("HTTP 409 session")
            if any(s.op != OP_REPORT for s in decoded.steps) and not self.absolute:
                raise ValueError("HTTP 409 absolute unavailable")
            if decoded.seq == self.seq and self.retained and body == self.last_payload:
                if self.retained["state"] == "running":
                    self._lease_at = self.clock()
                return copy.deepcopy(self.retained), {}, b""
            if self.retained and self.retained["state"] == "running":
                raise ValueError("HTTP 409 busy")
            if decoded.seq != self.seq + 1:
                raise ValueError("HTTP 409 sequence")
            self.seq, self.last_payload = decoded.seq, body
            self._steps, self._started = decoded.steps, self.clock()
            self._lease_at = self._started
            self._remaining_polls = self.running_polls
            self.retained = {"seq": self.seq, "crc": body[-4:].hex(), "state": "running", "completed": 0, "count": len(decoded.steps),
                             "released": None, "uart_status": 0, "reason": "", "elapsed_ms": 0,
                             "frame_id": self.frame_id, "input_age_ms": self._age()}
            if self.report_ms is not None:
                self._progress(int(query.get("wait_ms", [0])[0]))
            elif not self.running_polls:
                self._finish()
            result = self.retained
            if self.lost_response_once:
                self.lost_response_once = False
                raise TimeoutError("synthetic lost response after execution")
        elif route == "/command":
            if self.retained and self.retained["state"] == "running":
                raise ValueError("HTTP 409 busy")
            command = json.loads(body)
            op = 4 if command.get("op") == "absolute" else OP_REPORT
            report = bytes.fromhex(command["report"])
            if not (valid_report(report) if op == OP_REPORT else valid_absolute(report)):
                raise ValueError("HTTP 400 report")
            if not self.active or command["session"] != self.session:
                raise ValueError("HTTP 409 session")
            if op != OP_REPORT and not self.absolute:
                raise ValueError("HTTP 409 absolute unavailable")
            seq = command["seq"]
            if seq == self.seq and body == self.last_payload:
                pass
            elif seq == self.seq + 1:
                self.seq, self.last_payload, self.retained = seq, body, None
                self._apply(op, report)
            else:
                raise ValueError("HTTP 409 sequence")
            result = {"ok": True, "seq": seq}
            if op != OP_REPORT:
                result["op"] = "absolute"
            if self.lost_response_once:
                self.lost_response_once = False
                raise TimeoutError("synthetic lost response after command execution")
        else:
            raise ValueError("HTTP 404 endpoint")
        return copy.deepcopy(result), {}, b""
