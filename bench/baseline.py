"""Synthetic Pocket Agent tasks with raw samples and explicit outcome checks."""

import argparse
from collections import Counter
from dataclasses import dataclass
from functools import partial
import io
import json
import math
from pathlib import Path
import platform
import socket
import statistics
import struct
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from pytest import MonkeyPatch

# Test fixtures live beside the existing conformance and contract tests.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from fake_typesafe import FakeClock, FakeTransport, reply  # noqa: E402
from test_engine import FakeReader  # noqa: E402
from test_timeline import decoded_text  # noqa: E402
from test_wireless_sequence import FakeConnection, FakeResponse, transport_device  # noqa: E402
from wireless_fake_v3 import FakeDeviceV3  # noqa: E402

from agent_kit import engine, script, wireless_client  # noqa: E402
from agent_kit.jev import JevClient  # noqa: E402
from agent_kit.perception import Detection  # noqa: E402
from wireless_kvm import bridge  # noqa: E402
from wireless_kvm.sequence_wire import OP_ABSOLUTE, OP_REPORT  # noqa: E402
from wireless_kvm.timeline import PROFILES, Step  # noqa: E402


REPORT_MS = 4
SEED = 19
TYPING = {"us": "Hello ll aA !@#{}", "fr": "Allô ll aA é€@#{} âÊïÑ ¨~`!?"}


@dataclass(frozen=True)
class Case:
    name: str
    program: str
    profile: str = "robotic"
    layout: str = "us"
    text: str | None = None
    expected_code: str | None = None
    expected_checkpoints: int = 0
    fault: str | None = None
    pointer: bool = False


def cases():
    for profile in PROFILES:
        for layout, text in TYPING.items():
            for label, value in (("short", text), ("long", " ".join([text] * 3))):
                literal = value.replace("{", "{{").replace("}", "}}")
                yield Case(f"type-{label}-{profile}-{layout}", f"TYPE {literal}", profile, layout, text=value)
        yield Case(f"ground-click-{profile}", 'CLICK "Ready"\nEXPECT "Ready"', profile,
                   expected_checkpoints=1, pointer=True)
    yield Case("two-verified-input-groups", 'KEY enter\nTYPE ab\nEXPECT "Ready"\n'
               'KEY ctrl+a\nTYPE cd\nKEY enter\nEXPECT "Ready"', expected_checkpoints=2)
    yield Case("observe-change-after-input", "KEY enter\nEXPECT CHANGE", expected_checkpoints=1,
               fault="visual_change")
    yield Case("read-region", "READ IN top AS output")
    yield Case("checkpoint-missing-stops", 'EXPECT "Missing" WITHIN 100\nKEY enter',
               expected_code="expectation_timeout", expected_checkpoints=1)
    yield Case("paused-before-input", "KEY enter", expected_code="paused", fault="paused")
    yield Case("changed-capture-source", 'READ AS before\nCLICK "Ready"', expected_code="stale_observation",
               fault="source_changed")
    yield Case("cancel-in-flight", 'TYPE abc\nEXPECT "Ready"\nKEY enter',
               expected_code="input_not_confirmed", fault="cancel")
    yield Case("unconfirmed-report-stops", 'TYPE abc\nEXPECT "Ready"\nKEY enter',
               expected_code="input_not_confirmed", fault="ack")
    yield Case("exact-retry-after-lost-response", "TYPE Hello ll", text="Hello ll", fault="retry")
    yield Case("mock-jev-pass", 'EXPECT SEE "a synthetic dialog is visible" WITHIN 100',
               expected_checkpoints=1, fault="jev-pass")
    yield Case("mock-jev-uncertain-stops", 'EXPECT SEE "a synthetic dialog is visible" WITHIN 100\nKEY enter',
               expected_checkpoints=1, expected_code="expectation_timeout", fault="jev-uncertain")
    for fault in ("429", "529", "timeout", "malformed"):
        yield Case(f"mock-jev-{fault}", 'EXPECT SEE "a synthetic dialog is visible" WITHIN 100\nKEY enter',
                   expected_code="vision_failed", fault=f"jev-{fault}")


def summarize(samples):
    return {"median": round(statistics.median(samples), 6),
            "p95": round(sorted(samples)[math.ceil(.95 * len(samples)) - 1], 6), "n": len(samples)}


def forbid_network(*args, **kwargs):
    raise AssertionError("Synthetic benchmark must not open a socket or resolve a remote name")


def mock_jev(fault, key_file, clock):
    if not fault or not fault.startswith("jev-"):
        return None, None, []
    responses = {
        "jev-429": (429, b""),
        "jev-529": (529, b""),
        "jev-timeout": TimeoutError("synthetic timeout"),
        "jev-malformed": (200, b"{"),
        "jev-pass": (200, reply({"see": {"type": "noul", "noul": .9}})),
        "jev-uncertain": (200, reply({"see": {"type": "noul", "noul": .5}})),
    }
    transport = FakeTransport(responses[fault], clock=clock, duration=.025)
    backoffs = []

    def backoff(seconds):
        backoffs.append(seconds)
        clock.advance(seconds)

    client = JevClient(key_file, transport=transport, clock=clock, sleep=backoff, model="jev-1.14.0")
    return client, transport, backoffs


class PeerConnection(FakeConnection):
    """Route production Device.request through the existing in-process peer."""

    def __init__(self, peer):
        super().__init__()
        self.peer = peer

    def request(self, method, path, body, headers):
        self.answer = self.peer.request(method, path, body)[0]

    def getresponse(self):
        response = FakeResponse()
        response.read = lambda limit: json.dumps(self.answer).encode()
        return response


def check_outcome(case, peer, outcome, call_counts):
    details = {}
    success = (outcome.get("code") == case.expected_code
               and outcome["ok"] == (case.expected_code is None)
               and len(outcome["checkpoints"]) == case.expected_checkpoints)
    if case.expected_checkpoints:
        verdict = case.expected_code is None
        success &= all(row["passed"] == verdict for row in outcome["checkpoints"])
    success &= not outcome["replay_permitted"] and peer.keyboard == bytes(8) and peer.buttons == 0
    if case.text is not None:
        reports = [Step("relative", report) for op, report in peer.reports if op == OP_REPORT]
        try:
            decoded = decoded_text(reports, case.layout)
        except KeyError:
            decoded = ""
        details["typed_exact"] = decoded == case.text
        success &= details["typed_exact"]
    if case.pointer:
        points = [struct.unpack(">HH", report[:4]) for op, report in peer.reports if op == OP_ABSOLUTE]
        details["pointer_error_px"] = round(math.hypot(
            points[-1][0] * 320 / 32767 - 50.5, points[-1][1] * 180 / 32767 - 30.5), 6) if points else None
        success &= bool(points) and details["pointer_error_px"] < .02
    if case.name == "read-region":
        success &= outcome["reads"] == {"output": ["Ready"]} and not peer.reports
    if case.name == "two-verified-input-groups":
        success &= call_counts["POST /sequence"] == 2 and call_counts["GET /frame"] == 2
    if case.fault in {"cancel", "ack"}:
        success &= call_counts["POST /sequence"] == 1 and call_counts["POST /release"] >= 1
        success &= len(peer.reports) == (0 if case.fault == "cancel" else 1)
    elif case.expected_code is not None:
        success &= not peer.reports
    if case.fault == "retry":
        posts = [payload for method, path, payload in peer.calls if method == "POST" and path.startswith("/sequence?")]
        details["identical_sequence_retry"] = len(posts) == 2 and posts[0] == posts[1]
        success &= details["identical_sequence_retry"] and len(peer.reports) == outcome["reports"]
    return bool(success), details


def run_case(case, key_file):
    clock = FakeClock()
    immediate = case.fault in {"ack", "cancel", "retry"}
    peer = FakeDeviceV3(clock=clock, report_ms=None if immediate else REPORT_MS, advance=clock.advance,
                       running_polls=2 if case.fault == "cancel" else 0,
                       fail_at=1 if case.fault == "ack" else None, lost_response_once=case.fault == "retry")
    peer.capture_epoch = 1
    vision, transport, backoffs = mock_jev(case.fault, key_file, clock)
    reader = FakeReader([Detection("Ready", (20, 20, 80, 40), .99)])
    fake_time = SimpleNamespace(monotonic=clock, sleep=clock.advance)
    with MonkeyPatch.context() as scoped:
        for module in (bridge, engine, wireless_client):
            scoped.setattr(module, "time", fake_time)
        device = peer
        if case.fault == "retry":
            device = transport_device(scoped, [PeerConnection(peer), PeerConnection(peer)])
        client = wireless_client.WirelessAgentClient(bridge.Bridge(device), layout=case.layout)

        def wait(seconds):
            clock.advance(seconds)
            return client.bridge.cancelled.is_set()

        scoped.setattr(client.bridge.cancelled, "wait", wait)
        try:
            if case.fault != "paused":
                client.resume()
            peer.calls.clear()
            scoped.setattr(client, "compiler", partial(client.compiler, seed=SEED))
            if case.fault in {"source_changed", "cancel", "visual_change"}:
                request = peer.request
                changed_jpeg = io.BytesIO()
                if case.fault == "visual_change":
                    with Image.new("RGB", (320, 180), "blue") as image:
                        image.save(changed_jpeg, "JPEG")

                def inject_fault(method, path, payload=b""):
                    result = request(method, path, payload)
                    if case.fault == "source_changed" and path.startswith("/frame?"):
                        peer.capture_epoch += 1
                    if method == "POST" and path.startswith("/sequence?"):
                        if case.fault == "cancel":
                            client.bridge.cancelled.set()
                        if case.fault == "visual_change":
                            peer.image = changed_jpeg.getvalue()
                    return result

                scoped.setattr(peer, "request", inject_fault)
            runner = engine.Engine(client, reader, None, default_profile=case.profile, target_os="windows",
                                   layout=case.layout, raw_points=False, profile_lock=False, clock=clock,
                                   vision=vision)
            started_sim = clock()
            started_wall = perf_counter()
            outcome = runner.run(script.parse(case.program), cancelled=client.bridge.cancelled.is_set)
            wall_ms = (perf_counter() - started_wall) * 1000
            simulated_ms = (clock() - started_sim) * 1000
            call_counts = Counter(f"{method} {path.split('?')[0]}" for method, path, _ in peer.calls)
            success, details = check_outcome(case, peer, outcome, call_counts)
            if transport:
                expected_attempts = {"jev-429": 2, "jev-529": 2, "jev-timeout": 1, "jev-malformed": 1,
                                     "jev-pass": 1, "jev-uncertain": 3}
                success &= len(transport.calls) == expected_attempts[case.fault]
            return {
                "wall_ms": round(wall_ms, 6), "simulated_ms": round(simulated_ms, 6),
                "success": success, "observed_code": outcome.get("code"), "engine_ok": outcome["ok"],
                "application_success": outcome["application_success"], "reports": len(peer.reports),
                "acknowledged_reports": outcome["reports"], "device_requests": sum(call_counts.values()),
                "admitted_inputs": outcome["inputs"], "checkpoint_count": len(outcome["checkpoints"]),
                "device_requests_by_route": dict(call_counts), "fake_text_reader_calls": len(reader.calls),
                "mock_jev_attempts": len(transport.calls) if transport else 0,
                "mock_jev_clock_ms": round(1000 * (len(transport.calls) * transport.duration + sum(backoffs)),
                                           6) if transport else 0,
                "reasoning_model_calls": 0, **details,
            }
        finally:
            client.close()


def benchmark(repeats=7):
    if repeats < 1:
        raise ValueError("Repeat count must be positive")
    result = []
    with (TemporaryDirectory(prefix="pocket-bench-") as directory,
          patch.object(socket.socket, "connect", forbid_network),
          patch.object(socket.socket, "connect_ex", forbid_network),
          patch.object(socket, "getaddrinfo", forbid_network)):
        key_file = Path(directory) / "synthetic-key.txt"
        key_file.write_text("synthetic-test-value\n", encoding="ascii")
        # Prime Pillow's JPEG codecs and Python paths before collecting samples.
        run_case(next(cases()), key_file)
        for case in cases():
            samples = [run_case(case, key_file) for _ in range(repeats)]
            passes = sum(sample["success"] for sample in samples)
            result.append({
                "name": case.name, "profile": case.profile, "layout": case.layout,
                "expected_code": case.expected_code, "successes": passes, "success_rate": passes / repeats,
                "wall_ms": summarize([sample["wall_ms"] for sample in samples]),
                "simulated_ms": summarize([sample["simulated_ms"] for sample in samples]), "samples": samples,
            })
    return {
        "benchmark": "Pocket Agent synthetic engine baseline", "schema_version": 1, "seed": SEED,
        "simulated_report_ms": REPORT_MS, "platform": platform.platform(),
        "python": platform.python_version(), "repeats": repeats, "metered_api_usd": 0,
        "cases": result,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", default=7, type=int)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.repeats < 5:
        parser.error("A published baseline needs at least five repeats")
    result = benchmark(args.repeats)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    return int(any(case["success_rate"] != 1 for case in result["cases"]))


if __name__ == "__main__":
    raise SystemExit(main())
