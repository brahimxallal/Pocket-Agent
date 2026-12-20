"""Shared legacy wireless fake; no network, capture or input devices."""

import copy
import json


class FakeDevice:
    def __init__(self, capture=False, promicro=False):
        self.capture = capture
        self.calls = []
        self.fail = False
        self.frame_age = 5
        self.frame_id = 1
        self.connect_response = {"session": "a" * 32, "watchdog_ms": 1500}
        self.status_response = {"video": False, "mouse": "relative"}
        if capture:
            capability = {"revision": 1, "capture": True, "promicro": promicro,
                          "ready": promicro, "reason": "ready" if promicro else "legacy_promicro"}
            self.connect_response.update(boot_id="b" * 32, absolute_pointer=copy.deepcopy(capability))
            self.status_response.update(boot_id="b" * 32, control_connected=True,
                                        absolute_pointer=copy.deepcopy(capability))

    def request(self, method, path, body=b""):
        self.calls.append((method, path, body))
        if self.fail:
            raise TimeoutError("synthetic lost ACK")
        if path == "/connect":
            return copy.deepcopy(self.connect_response), {}, b""
        if path == "/status":
            return copy.deepcopy(self.status_response), {}, b""
        if path == "/release":
            return {"ok": True}, {}, b""
        if path.startswith("/frame"):
            return None, {"x-frame-age-ms": str(self.frame_age), "x-frame-id": str(self.frame_id)}, b"\xff\xd8synthetic\xff\xd9"
        payload = json.loads(body)
        tagged = "op" in payload
        if set(payload) != ({"session", "seq", "report", "op"} if tagged else {"session", "seq", "report"}):
            raise ValueError("Invalid command shape")
        if type(payload["seq"]) is not int or not 1 <= payload["seq"] <= 0xffffffff:
            raise ValueError("Invalid sequence")
        report = payload["report"]
        if not isinstance(report, str) or len(report) != 24 or any(c not in "0123456789abcdef" for c in report):
            raise ValueError("Invalid report hex")
        if tagged:
            if not self.capture or payload["op"] != "absolute":
                raise ValueError("Unsupported command shape")
            data = bytes.fromhex(report)
            if data[0] & 128 or data[2] & 128 or any(data[4:]):
                raise ValueError("Invalid absolute data")
            if not self.status_response["absolute_pointer"]["ready"]:
                raise ValueError("Absolute pointer unavailable")
        ack = {"ok": True, "seq": payload["seq"]}
        if tagged:
            ack["op"] = "absolute"
        return ack, {}, b""
