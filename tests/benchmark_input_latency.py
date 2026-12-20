"""Measure input latency with a fake ESP32 only; never reads the active config/token.

Run: py -3.14 tests/benchmark_input_latency.py --output runs/input-latency.json
Injected UDP reply delays approximate transport costs, not USB/target application behavior.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_agent_api import Harness  # noqa: E402
from test_agent_kit import StubTestCase, TOKEN  # noqa: E402
from agent_kit.kvm_client import LocalKVMClient  # noqa: E402
from agent_kit.mcp_server import McpServer  # noqa: E402
from kvm.keys import text_to_steps  # noqa: E402
import kvm.link as link_module  # noqa: E402


def distribution(values):
    ordered = sorted(values)
    return {"median_ms": round(statistics.median(values), 3),
            "p95_ms": round(ordered[min(len(ordered) - 1, int(len(ordered) * .95))], 3),
            "samples": len(values)}


def measure(call, count):
    values = []
    for _ in range(count):
        started = time.perf_counter()
        result = call()
        values.append((time.perf_counter() - started) * 1000)
        assert result.get("ok", not result.get("isError", False)), result
    return distribution(values)


def benchmark(hold_mode="current", focused=False):
    results = {"scope": "synthetic local UDP fake, no hardware or active configuration", "hold_mode": hold_mode,
               "python_version": sys.version.split()[0],
               "link_sha256": hashlib.sha256((ROOT / "kvm/link.py").read_bytes()).hexdigest(), "typing": []}
    harness = Harness()
    link = harness.app.link
    agent = harness.app.agent
    client = LocalKVMClient(f"http://127.0.0.1:{harness.port}", token=harness.token)
    accounting = {"hold_ms": 0.0, "hold_cpu_ms": 0.0, "exchange_ms": 0.0, "frames": 0, "waits": 0}
    hold_samples = {}
    inside_hold = False
    original_hold, original_exchange = link._hold, link._exchange
    original_cv_wait = link._cv.wait
    original_link_time = link_module.time

    def counted_cv_wait(timeout=None):
        if inside_hold:
            accounting["waits"] += 1
        return original_cv_wait(timeout)

    link._cv.wait = counted_cv_wait

    def counted_sleep(seconds):
        if inside_hold:
            accounting["waits"] += 1
        time.sleep(seconds)

    link_module.time = SimpleNamespace(monotonic=time.monotonic, sleep=counted_sleep)

    def precise_hold(item):
        deadline = time.monotonic() + item.hold_ms / 1000
        while True:
            with link._cv:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or link._hold_interrupted(item):
                    return
            accounting["waits"] += 1
            time.sleep(min(remaining, .005))
            with link._cv:
                if link._hold_interrupted(item):
                    return
            if deadline - time.monotonic() > 0:
                link._refresh_held(item)

    def timed_hold(item):
        nonlocal inside_hold
        started = time.perf_counter()
        cpu_started = time.thread_time()
        inside_hold = True
        try:
            return precise_hold(item) if hold_mode == "sleep" else original_hold(item)
        finally:
            inside_hold = False
            elapsed = (time.perf_counter() - started) * 1000
            accounting["hold_ms"] += elapsed
            accounting["hold_cpu_ms"] += (time.thread_time() - cpu_started) * 1000
            hold_samples.setdefault(item.hold_ms, []).append(elapsed)

    def timed_exchange(frame, item):
        started = time.perf_counter()
        try:
            return original_exchange(frame, item)
        finally:
            accounting["exchange_ms"] += (time.perf_counter() - started) * 1000
            accounting["frames"] += 1

    link._hold, link._exchange = timed_hold, timed_exchange
    try:
        # Avoid periodic ping samples contaminating the measured input accounting.
        link.next_ping_at = time.monotonic() + 3600
        cases = [(0, "lower", "normal"), (0, "lower", "fast"),
                                     (3, "lower", "normal"), (3, "lower", "fast"),
                                     (3, "mixed", "normal"), (3, "mixed", "fast")]
        if focused:
            cases = cases[-2:]
        for delay_ms, kind, speed in cases:
            harness.udp.delay = delay_ms / 1000
            text = ("abcdef " * 16)[:111] if kind == "lower" else ("AbC!9z " * 16)[:111]
            steps, _, typed = text_to_steps(text, "us", speed)
            observations = []
            for _ in range(2):
                hold_samples.clear()
                for key in accounting:
                    accounting[key] = 0
                before = len(harness.device.key_events)
                started = time.perf_counter()
                code, result = agent.run([{"type": "type", "text": text, "speed": speed}])
                elapsed = (time.perf_counter() - started) * 1000
                assert code == 200 and result["status"] == "done", result
                assert not harness.device.keys and not harness.device.violations
                observations.append({"wall_ms": round(elapsed, 3),
                                     **{key: round(value, 3) for key, value in accounting.items()},
                                     "key_events": len(harness.device.key_events) - before,
                                     "hold_distribution": {key: distribution(values) for key, values in hold_samples.items()}})
            row = {"reply_delay_ms": delay_ms, "text_kind": kind, "chars": typed, "speed": speed,
                   "requested_hold_ms": sum(step[2] for step in steps), "observations": observations}
            results["typing"].append(row)
            print(json.dumps(row), flush=True)

        harness.udp.delay = 0
        results["zero_wait_direct_agent"] = measure(lambda: agent.run([{"type": "wait", "ms": 0}])[1], 40)
        results["zero_wait_http_client"] = measure(lambda: client.wait(0), 40)
        # One click at a new position currently emits an initial move and a positioned click.
        before = len(harness.device.commands())
        result = client.click(40, 60, space="percent")
        assert result["status"] == "done"
        results["click_wire_commands"] = [name for name, _ in harness.device.commands()[before:]]
    finally:
        harness.close()
        link_module.time = original_link_time

    StubTestCase.setUpClass()
    try:
        client = LocalKVMClient(StubTestCase.url, token=TOKEN)
        results["stub_http_client"] = measure(lambda: client.wait(0), 100)
        mcp = McpServer(client)
        # The historical status stub predates control epochs. Register its synthetic shot directly.
        shot = client.screenshot()
        mcp.observations[shot.observation_id] = shot
        # This is normal MCP validation + HTTP, with a synthetic observation and no stdio scheduling.
        results["stub_mcp_dispatch_http"] = measure(lambda: mcp.call_tool({"name": "wait", "arguments": {
            "ms": 0, "observation_id": "stub-observation"}}), 100)
    finally:
        StubTestCase.tearDownClass()
    condition = threading.Condition()
    results["wait_primitives"] = []
    for duration in (4, 6, 10, 14):
        for method in ("condition", "event", "sleep"):
            elapsed = []
            for _ in range(30):
                started = time.perf_counter()
                if method == "condition":
                    with condition:
                        condition.wait(duration / 1000)
                elif method == "event":
                    threading.Event().wait(duration / 1000)
                else:
                    time.sleep(duration / 1000)
                elapsed.append((time.perf_counter() - started) * 1000)
            results["wait_primitives"].append({"requested_ms": duration, "method": method, **distribution(elapsed)})
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hold-mode", choices=("current", "sleep"), default="current")
    parser.add_argument("--focused", action="store_true")
    args = parser.parse_args()
    result = benchmark(args.hold_mode, args.focused)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in result.items() if key != "typing"}), flush=True)
