"""Operator-only board acceptance, outside the MCP approval layer.

Development runs this tool only against tests/wireless_fake_v3.py (FakeDeviceV3),
never hardware. A model must not run an actuating stage on its own initiative.
Only explicit --actuate allows non-neutral reports. Delivery is not application
success; uncertain input is never replayed by this tool.
"""
import argparse
from datetime import datetime, timezone
import http.client
from io import BytesIO
import json
import math
import random
from pathlib import Path
import statistics
import sys
import threading
import time
import uuid
import warnings

from wireless_kvm.bridge import Bridge, Device
from wireless_kvm.sequence_wire import OP_REPORT, WireStep, encode_sequence
from wireless_kvm.timeline import Compiler, PROFILES, Step


ROOT = Path(__file__).resolve().parents[1]
STAGES = ("status", "link", "neutral", "cancel", "lease", "frames", "typing", "pointer", "safe")
FEATURES = ("sequence", "frame_meta", "uart_retry")
ERRORS = (OSError, ValueError, KeyError, TypeError, http.client.HTTPException)
LIMITS = "HID acknowledgement is delivery only; replay_permitted:false; no hardware verified by the implementer."


def typing_line(profile, number):
    """A deterministic 100-character line with a unique, deliberate ending."""
    rng = random.Random(19 + list(PROFILES).index(profile) * 10 + number)
    prefix, marker = f"{profile} {number:02d} ", f" end {profile} {number:02d}"
    body = ""
    while len(prefix + body + marker) < 100:
        previous = (prefix + body)[-1]
        body += rng.choice("abcdefghijklmnopqrstuvwxyz0123456789 ".replace(previous, ""))
    return prefix + body + marker


class Refused(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Name only known flags; argparse's message may contain private values.
        flags = [flag for action in self._actions for flag in action.option_strings if flag in message]
        raise Refused("invalid arguments" + (": " + ", ".join(flags) if flags else ""))


def _number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def _boolean(value):
    return value if type(value) is bool else None


def _choice(value, choices):
    return value if isinstance(value, str) and value in choices else None


def _summary(status):
    features = status.get("features") or {}
    boot = status.get("boot_id", "")
    return {"boot": boot[:8] if isinstance(boot, str) and all(c in "0123456789abcdef" for c in boot) else "",
            "api": _number(status.get("api")),
            "features": {key: _number(features.get(key)) for key in FEATURES} if isinstance(features, dict) else {},
            "uart_baud": _number(status.get("uart_baud"))}


def _device(args):
    config = ROOT / "wireless.private" / "mcp-client.json"
    options = {}
    if config.exists():
        values = json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["wireless-kvm"]["args"]
        options = {key: values[values.index(key) + 1] for key in ("--url", "--token-file", "--ca-file")}
    url = args.url or options.get("--url")
    if not url:
        raise Refused("--url required when client configuration is absent")
    return Device(url, args.token_file or options.get("--token-file", ROOT / "wireless.private" / "device-token"),
                  args.ca_file or options.get("--ca-file", ROOT / "wireless.private" / "device-cert.pem"),
                  pin_certificate=args.pin_certificate)


class Acceptance:
    def __init__(self, args, device, clock, sleep, reader, stdout):
        self.args, self.device = args, device
        self.clock, self.sleep, self.reader, self.stdout = clock, sleep, reader, stdout
        self.bridge = Bridge(device)
        self.owned = False

    def check(self, name, expected, actual, passed):
        self.record["checks"].append(dict(name=name, expected=expected, actual=actual, **{"pass": passed}))
        label = "INFO" if passed is None else "PASS" if passed else "FAIL"
        print(f"{self.record['stage']}: {label} {name}: {json.dumps(actual)}", file=self.stdout)

    def status(self):
        return self.bridge.status()["device"]

    def release(self):
        # run_steps already releases exactly once on an unknown outcome.
        if self.release_attempted:
            return
        self.release_attempted = True
        try:
            result = self.bridge.action("release_all", {}, uuid.uuid4().hex)
            confirmed = result.get("outcome") == "acknowledged"
        except (*ERRORS, KeyboardInterrupt):
            confirmed = False
        self.record["measurements"]["physical_release_confirmed"] = confirmed
        self.check("release acknowledged", True, confirmed, confirmed)

    def status_checks(self, status):
        self.check("api", 3, _number(status.get("api")), status.get("api") == 3)
        features = _summary(status)["features"]
        for feature in FEATURES:
            self.check(feature, 1, features.get(feature), features.get(feature) == 1)
        self.status_summary(status)

    def status_summary(self, status):
        video = status.get("video") or {}
        net = status.get("net") or {}
        self.record["measurements"]["status"] = {
            "control_connected": _boolean(status.get("control_connected")), "killed": _boolean(status.get("killed")),
            "uart_baud": _number(status.get("uart_baud")), "uart_failures": _number(status.get("uart_failures")),
            "heap_internal_free": _number(status.get("heap_internal_free")),
            "heap_internal_min": _number(status.get("heap_internal_min")),
            "video": {**{key: _number(video.get(key)) for key in
                         ("width", "height", "frames", "capture_epoch", "frame_age_ms", "open_age_ms",
                          "frames_received", "frames_published", "recoveries", "self_recoveries")},
                      "stream_open": _boolean(video.get("stream_open")),
                      "hd_available": _boolean(video.get("hd_available")),
                      "state": _choice(video.get("state"), ("no_device", "waiting_first", "fresh", "late",
                                                           "stalled", "reconfiguring", "power_cycle_required")),
                      "stall_cause": _choice(video.get("stall_cause"),
                                             ("none", "disconnected", "no_first_frame", "no_callbacks", "invalid_frames")),
                      "auto_recovery": _choice(video.get("auto_recovery"), ("off",))},
            "streaming": _boolean(video.get("streaming")),
            "network": {"active": _number(net.get("active")), "stored": _number(net.get("stored")),
                        "setup_ap": _boolean(net.get("setup_ap"))}}

    def timeline(self, steps, compiler=None, measurement=None):
        started = self.clock()
        result = self.bridge.run_steps(steps, uuid.uuid4().hex,
                                       keyboard=compiler.keyboard if compiler else bytes(8),
                                       buttons=compiler.buttons if compiler else 0)
        result["latency_ms"] = (self.clock() - started) * 1000
        return self.outcome(result, measurement=measurement)

    def outcome(self, result, *, expect_cancel=False, measurement=None):
        m = self.record["measurements"]
        m["reports_planned"] = m.get("reports_planned", 0) + result["reports_total"]
        m["reports_acknowledged"] += result["reports_acknowledged"]
        if "physical_release_confirmed" in result:
            self.release_attempted = True
            m["physical_release_confirmed"] = result["physical_release_confirmed"]
            self.check("release acknowledged", True, result["physical_release_confirmed"],
                       result["physical_release_confirmed"])
        known = result["outcome"] == "acknowledged"
        if not expect_cancel:
            self.check("reports acknowledged", result["reports_total"], result["reports_acknowledged"], known)
        elapsed = result["latency_ms"]
        details = {"transport": result["transport"], "reports_sent": result["reports_total"],
                "delivery_barrier": result["delivery_barrier"],
                "delivery_barrier_reports": result["delivery_barrier_reports"],
                "reports_acknowledged": result["reports_acknowledged"], "request_count": result["request_count"],
                "elapsed_ms": elapsed, "ms_per_report": elapsed / result["reports_acknowledged"]
                if result["reports_acknowledged"] else None}
        if measurement is not None:
            measurement.update(details)
        if not known and not expect_cancel:
            raise ValueError("unconfirmed input; never replay")
        return details

    def neutral(self):
        rounds = self.record["measurements"]["rounds"] = []
        for _ in range(self.args.rounds):
            rounds.append(self.timeline([Step("relative", bytes(12))] * self.args.reports))

    def cancelled_result(self, result, *, lease=False):
        state = result.get("state")
        self.record["measurements"]["device_state"] = state if state in ("running", "done", "failed", "cancelled") else None
        self.check("device cancelled", "cancelled", self.record["measurements"]["device_state"], state == "cancelled")
        released = result.get("released") is True
        self.check("device released", True, released, released)
        if lease:
            reason = "lease" if result.get("reason") == "lease" else None
            self.record["measurements"]["reason"] = reason
            self.check("lease expired", "lease", reason, reason == "lease")

    def sequence_identity(self, result, seq, payload, count):
        valid = (type(result.get("seq")) is int and result["seq"] == seq
                 and result.get("crc") == payload[-4:].hex() and type(result.get("count")) is int
                 and result["count"] == count and type(result.get("completed")) is int
                 and 0 <= result["completed"] <= count)
        self.check("sequence identity", True, valid, valid)
        return valid

    def cancel(self):
        if not self.bridge.features.get("sequence"):
            raise Refused("cancel measurement requires sequence firmware")
        result, errors = [], []
        steps = [Step("relative", bytes(12), 500)] * 6
        seq = self.bridge.seq + 1
        payload = encode_sequence(self.bridge.session, seq, [WireStep(OP_REPORT, step.report, step.delay_ms) for step in steps]
                                  + [WireStep(OP_REPORT, bytes(12), 0)])

        def run():
            try:
                result.append(self.bridge.run_steps(steps, uuid.uuid4().hex, keyboard=bytes(8), buttons=0))
            except (*ERRORS, KeyboardInterrupt) as exc:
                errors.append(type(exc).__name__)
        worker = threading.Thread(target=run, name="accept-neutral-cancel")
        worker.start()
        interrupted = None
        try:
            self.sleep(.5)
        except (*ERRORS, KeyboardInterrupt) as exc:
            interrupted = exc
        finally:
            # Publish cancellation before waiting for Bridge's lock, like agent release.
            self.bridge.cancelled.set()
            worker.join()
        if errors or not result:
            raise ValueError("neutral worker unconfirmed")
        outcome = result[0]
        self.outcome(outcome, expect_cancel=True)
        if interrupted is not None:
            raise interrupted
        m = self.record["measurements"]
        m["outcome"] = "unknown" if outcome["outcome"] != "acknowledged" else "acknowledged"
        self.check("interrupted outcome", "unknown", m["outcome"], m["outcome"] == "unknown")
        self.check("partial acknowledgement", True, m["reports_acknowledged"] < m["reports_sent"],
                   m["reports_acknowledged"] < m["reports_sent"])
        final = self.device.request("GET", f"/sequence?seq={seq}&wait_ms=0")[0]
        self.sequence_identity(final, seq, payload, len(steps) + 1)
        self.cancelled_result(final)

    def lease(self):
        if not self.bridge.features.get("sequence"):
            raise Refused("lease measurement requires sequence firmware")
        with self.bridge.lock:
            self.bridge.seq += 1
            seq = self.bridge.seq
            session = self.bridge.session
        payload = encode_sequence(session, seq, [WireStep(OP_REPORT, bytes(12), 1000)] * 6)
        m = self.record["measurements"]
        m["reports_planned"] = 6
        self.device.request("POST", "/sequence?wait_ms=0", payload)
        start = self.clock()
        self.sleep(3.2)  # Deliberately no request, poll, retry or keepalive in this interval.
        m["silence_ms"] = round((self.clock() - start) * 1000, 3)
        final = self.device.request("GET", f"/sequence?seq={seq}&wait_ms=0")[0]
        valid = self.sequence_identity(final, seq, payload, 6)
        if valid:
            m["reports_acknowledged"] = final["completed"]
        self.cancelled_result(final, lease=True)

    def screenshot(self):
        return self.bridge.screenshot(raw=True, min_input_age_ms=0)

    def frames(self):
        if not self.bridge.features.get("frame_meta"):
            raise Refused("frame measurement requires frame metadata firmware")
        ids, downloads = set(), []
        start = self.clock()
        last = {}
        try:
            while self.clock() - start < self.args.seconds:
                last = self.bridge.frame_meta()
                if (type(last.get("id")) is not int or last["id"] < 0
                        or _number(last.get("age_ms")) is None or not 0 <= last["age_ms"] <= 750):
                    raise ValueError("invalid or stale metadata")
                ids.add(last["id"])
                if self.args.fetch and len(downloads) < 3:
                    sent = self.clock()
                    frame = self.screenshot()
                    downloads.append({"bytes": len(frame["data"]), "elapsed_ms": round((self.clock() - sent) * 1000, 3)})
                    del frame
                remaining = self.args.seconds - (self.clock() - start)
                if remaining > 0:
                    self.sleep(min(.1, remaining))
        except ValueError as exc:
            if "503" in str(exc):
                self.check("fresh video", True, "no fresh video", False)
            else:
                self.check("fresh video", True, False, False)
            raise
        finally:
            elapsed = max(0, self.clock() - start)
            self.record["measurements"].update(distinct_frames=len(ids), frames_per_second=len(ids) / elapsed if elapsed else None,
                                               sample_seconds=elapsed, interval_ms=_number(last.get("interval_ms")),
                                               stable=_number(last.get("stable")), downloads=downloads)
        self.check("live frame progression", True, len(ids) > 1, len(ids) > 1)

    def compiler(self, profile, *, pointer=None):
        return Compiler(profile, layout=self.args.layout or "us", seed=19, keyboard=bytes(8), buttons=0,
                        pointer=pointer, report_ms=self.bridge.link_report_ms)

    def count_check(self, name, expected, actual, sequence):
        self.check(name, expected if sequence else None, actual, actual <= expected if sequence else None)

    def typing(self):
        profiles = self.record["measurements"]["profiles"] = {}
        for profile in PROFILES:
            compiler = self.compiler(profile)
            m = profiles[profile] = {"lines": [], "verified": False if self.args.verify else None}
            try:
                for number in range(1, self.args.repeat + 1):
                    line = typing_line(profile, number)
                    steps = compiler.text(line) + compiler.key("ENTER")
                    item = {"number": number, "characters_expected": 100,
                            "verified": False if self.args.verify else None}
                    if self.args.verify:
                        item.update(first_difference=0, characters_read=0)
                    m["lines"].append(item)
                    self.timeline(steps, compiler, measurement=item)
                    if profile == "robotic":
                        sequence = item["transport"] == "sequence"
                        self.count_check("T1 requests at most", 3, item["request_count"], sequence)
                        self.count_check("T1 reports at most", 110, item["reports_sent"], sequence)
            finally:
                m.update(transport=m["lines"][0]["transport"] if m["lines"] and "transport" in m["lines"][0] else None,
                         characters=100 * len(m["lines"]))
                for field in ("reports_sent", "reports_acknowledged", "request_count", "elapsed_ms"):
                    m[field] = sum(item.get(field, 0) for item in m["lines"])
                m["characters_per_second"] = m["characters"] * 1000 / m["elapsed_ms"] if m["elapsed_ms"] else None
            if self.args.verify:
                self.verify_lines([typing_line(profile, n) for n in range(1, self.args.repeat + 1)], m)

    def verify_lines(self, lines, measurements):
        # Pillow is operator-approved here only, alongside the optional local OCR.
        image = None
        try:
            from agent_kit.textreader import TextReader
            from PIL import Image
            # Firmware waits for a frame captured after this render window.
            # Delivery alone does not mean the editor has rendered.
            frame = self.bridge.screenshot(raw=True, min_input_age_ms=100)
            if frame["boot_id"] != self.bridge.control_boot:
                raise ValueError("capture generation changed")
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(BytesIO(frame["data"]), formats=("JPEG",)) as source:
                    width, height = source.size
                    if width > 8192 or height > 8192 or width * height > 16_777_216:
                        raise ValueError("image exceeds size limit")
                    image = source.convert("RGB")
            if self.reader is None:
                self.reader = TextReader()
            detections = tuple(self.reader.read(image, binding=(frame["boot_id"], width, height)))
            # OCR can split a physical line into boxes. Include every box on
            # that row so an extra suffix cannot hide outside an exact box.
            rows = []
            for detection in sorted(detections, key=lambda d: (d.bbox[1], d.bbox[0])):
                y0, y1 = detection.bbox[1], detection.bbox[3]
                for row in rows:
                    if max(y0, row[0]) < min(y1, row[1]):
                        row[0], row[1] = max(y0, row[0]), min(y1, row[1])
                        row[2].append(detection)
                        break
                else:
                    rows.append([y0, y1, [detection]])
            read_lines = [" ".join(" ".join(d.text for d in sorted(row[2], key=lambda d: d.bbox[0])).split())
                          for row in rows]
            measurements["lines_read"] = len(read_lines)
            m = self.record["measurements"]
            m["lines_read"] = m.get("lines_read", 0) + len(read_lines)
            for line, item in zip(lines, measurements["lines"]):
                expected = " ".join(line.split())

                def difference(actual):
                    return next((i for i, (a, b) in enumerate(zip(expected, actual)) if a != b),
                                min(len(expected), len(actual)))

                # Prefix agreement selects diagnostics only, never success.
                actual = expected if expected in read_lines else max(read_lines, key=difference, default="")
                item.update(verified=actual == expected, characters_expected=len(line))
                if not item["verified"]:
                    item.update(first_difference=difference(actual), characters_read=len(actual))
                else:
                    item.pop("first_difference", None)
                    item.pop("characters_read", None)
        except Exception:
            for item in measurements["lines"]:
                item.update(verified=False, characters_expected=100, first_difference=0, characters_read=0)
            measurements["verified"] = False
            raise ValueError("local verification unavailable") from None
        finally:
            if image is not None:
                image.close()
        measurements["verified"] = all(item["verified"] for item in measurements["lines"])
        for item in measurements["lines"]:
            self.check("typed line exact", True, item["verified"], item["verified"])
        if not measurements["verified"]:
            raise ValueError("typed line unverified")

    def pointer(self):
        if not self.bridge.absolute_pointer["ready"]:
            raise Refused("absolute pointer readiness required")
        profiles = self.record["measurements"]["profiles"] = {}
        pointer = None
        for profile in PROFILES:
            compiler = self.compiler(profile, pointer=pointer)
            moves = profiles[profile] = {"moves": []}
            for x, y in ((.5, .5), (.2, .2), (.8, .2), (.8, .8), (.2, .8)):
                steps = compiler.move(x, y)
                moves["moves"].append(dict(self.timeline(steps, compiler), point=[x, y]))
            pointer = compiler.pointer
        if self.args.click:
            # T2 includes the three-report robotic click and its delivery barrier.
            compiler = self.compiler("robotic", pointer=pointer)
            m = self.timeline(compiler.click(.5, .5), compiler)
            self.record["measurements"]["click"] = m
            sequence = m["transport"] == "sequence"
            self.check("T2 requests", 1 if sequence else None, m["request_count"],
                       m["request_count"] == 1 if sequence else None)
            self.check("T2 reports", 4 if sequence else None, m["reports_sent"],
                       m["reports_sent"] == 4 if sequence else None)

    def run_stage(self, stage):
        # Meter at the existing request boundary, retaining Device's type,
        # cancellation binding, TLS behavior and deduplicated resend unchanged.
        request = self.device.request

        def measured(method, path, body=b""):
            route = path.partition("?")[0]
            m = self.record["measurements"]
            if method == "POST" and route in ("/command", "/sequence"):
                m["reports_sent"] += 1 if route == "/command" else int.from_bytes(body[24:26], "big")
            started = self.clock()
            try:
                return request(method, path, body)
            finally:
                timings = (self.device.last_request_timings if isinstance(self.device, Device)
                           else [round((self.clock() - started) * 1000, 3)])
                self.round_trips.extend(timings)
        self.device.request = measured
        try:
            return self._run_stage(stage)
        finally:
            self.device.request = request

    def _run_stage(self, stage):
        self.record = {"tool": "pocket-accept", "version": 2, "stage": stage,
                       "started_utc": datetime.now(timezone.utc).isoformat(), "pass": False,
                       "checks": [], "measurements": {"reports_sent": 0, "reports_acknowledged": 0,
                                                        "replay_permitted": False},
                       "device": {}, "limits": LIMITS}
        self.round_trips, self.release_attempted = [], False
        start, attempted, refused = self.clock(), False, False
        try:
            before = self.status()
            self.record["device"] = _summary(before)
            self.status_summary(before)
            if stage == "status":
                self.status_checks(before)
            else:
                if before.get("killed"):
                    raise Refused("kill switch latched; physical reset required")
                if before.get("control_connected") and not (self.args.take_over or self.owned):
                    raise Refused("existing session; operator --take-over required")
                if stage in ("typing", "pointer") and not self.args.actuate:
                    description = f"{3 * self.args.repeat} fixed 100-character lines plus Enter" if stage == "typing" else "five pointer moves per profile and an optional click"
                    raise Refused(f"would send {description}; operator --actuate required")
                if stage == "typing" and self.args.layout is None:
                    raise Refused("typing requires --layout us|fr")
                if stage == "typing" and self.args.verify:
                    # Verification reads the screen back. Refuse before the first
                    # keystroke, and before taking the session, when it cannot.
                    try:
                        if self.bridge.frame_meta() is None:
                            self.bridge.screenshot(raw=True)
                    except ERRORS:
                        raise Refused("no fresh video; --verify cannot read the screen back, "
                                      "nothing sent") from None
                attempted = True
                self.bridge.connect()
                self.bridge.cancelled.clear()
                self.owned = True
                if stage == "link":
                    connected = self.status()
                    baud = _number(connected.get("uart_baud"))
                    self.check("negotiated baud", 250000, baud, baud == 250000)
                    ready = self.bridge.absolute_pointer["ready"]
                    self.check("absolute ready", True, ready, ready)
                elif stage == "neutral":
                    self.neutral()
                elif stage == "cancel":
                    self.cancel()
                elif stage == "lease":
                    self.lease()
                elif stage == "frames":
                    self.frames()
                elif stage == "typing":
                    self.typing()
                elif stage == "pointer":
                    self.pointer()
        except Refused as exc:
            refused = True
            self.check("refused", None, str(exc), None)
        except (*ERRORS, KeyboardInterrupt):
            self.check("stage completed", True, False, False)
        finally:
            if attempted:
                self.release()
                try:
                    after = self.status()
                    self.record["device"] = _summary(after)
                    self.status_summary(after)
                    if stage == "neutral":
                        first, last = _number(before.get("uart_failures")), _number(after.get("uart_failures"))
                        delta = last - first if first is not None and last is not None else None
                        self.record["measurements"]["uart_failure_delta"] = delta
                        self.check("UART failure delta", 0 if delta is not None else None, delta,
                                   delta == 0 if delta is not None else None)
                except ERRORS:
                    self.check("final status available", True, False, False)
        measurements = self.record["measurements"]
        elapsed = round((self.clock() - start) * 1000, 3)
        measurements.update(elapsed_ms=elapsed, request_count=len(self.round_trips),
                            ms_per_report=elapsed / measurements["reports_acknowledged"]
                            if measurements["reports_acknowledged"] else None,
                            round_trips_ms={"count": len(self.round_trips), "min": min(self.round_trips, default=None),
                                            "median": statistics.median(self.round_trips) if self.round_trips else None,
                                            "max": max(self.round_trips, default=None)})
        failed = any(check["pass"] is False for check in self.record["checks"])
        self.record["pass"] = False if failed else None if refused else True
        with self.args.output.open("a", encoding="utf-8", newline="\n") as output:
            output.write(json.dumps(self.record, allow_nan=False) + "\n")
        return 1 if failed else 2 if refused else 0


def main(argv=None, *, device=None, clock=time.monotonic, sleep=time.sleep, reader=None, stdout=None):
    stdout = stdout if stdout is not None else sys.stdout
    parser = Parser(description=__doc__)
    parser.add_argument("stage", choices=STAGES)
    parser.add_argument("--output", type=Path, default=ROOT / ".tmp" / "acceptance" /
                        f"accept-{datetime.now(timezone.utc):%Y-%m-%d}.jsonl")
    for flag in ("pin-certificate", "take-over", "actuate", "verify", "fetch", "click"):
        parser.add_argument("--" + flag, action="store_true")
    for flag in ("url", "token-file", "ca-file"):
        parser.add_argument("--" + flag)
    parser.add_argument("--layout", choices=("us", "fr"))
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--reports", type=int, default=1024)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--seconds", type=float, default=3)
    try:
        args = parser.parse_args(argv)
        for flag, value, upper in (("--reports", args.reports, 1024), ("--rounds", args.rounds, 100),
                                  ("--repeat", args.repeat, 10)):
            if not 1 <= value <= upper:
                raise Refused(f"{flag} must be in 1..{upper}")
        if not 0 < args.seconds <= 60:
            raise Refused("--seconds must be finite and greater than 0, at most 60")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        device = device if device is not None else _device(args)
        acceptance = Acceptance(args, device, clock, sleep, reader, stdout)
        stages = ("status", "link", "neutral", "cancel", "lease", "frames") if args.stage == "safe" else (args.stage,)
        for stage in stages:
            code = acceptance.run_stage(stage)
            if code:
                return code
        return 0
    except Refused as exc:
        print(f"REFUSED: {exc}", file=stdout)
        return 2
    except ERRORS:
        print("FAIL: device or local record unavailable; private error details omitted", file=stdout)
        return 1
    finally:
        if isinstance(device, Device):
            device.close_video()
            device.close_control()


if __name__ == "__main__":
    sys.exit(main())
