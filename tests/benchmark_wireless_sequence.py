"""Request/report counts only, against synthetic peers; no hardware speed claims.

Run from the checkout: python -B tests/benchmark_wireless_sequence.py
"""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch


def benchmark():
    from wireless_fake_legacy import FakeDevice
    from wireless_fake_v3 import FakeDeviceV3
    from wireless_kvm import bridge
    from wireless_kvm.timeline import Compiler, PROFILES

    measurements = []
    text = ("The quick brown fox jumps over the lazy dog. " * 3)[:100]
    for profile in PROFILES:
        for operation in ("type_100", "click"):
            c = Compiler(profile, layout="us", seed=19)
            steps = c.text(text) if operation == "type_100" else c.click(.5, .5)
            for transport in ("sequence", "per_report"):
                now = [100.0]
                clock = SimpleNamespace(monotonic=lambda: now[0])
                def advance(seconds):
                    now[0] += seconds
                d = FakeDeviceV3(clock=clock.monotonic, report_ms=4, advance=advance) if transport == "sequence" else FakeDevice(True, True)
                b = bridge.Bridge(d)
                def wait(seconds):
                    now[0] += seconds
                    return b.cancelled.is_set()
                with patch.object(bridge, "time", clock), patch.object(b.cancelled, "wait", wait):
                    b.connect()
                    d.calls.clear()
                    result = b.run_steps(steps, "benchmark", keyboard=c.keyboard, buttons=c.buttons)
                reports = len(d.reports) if transport == "sequence" else sum(p == "/command" for _, p, _ in d.calls)
                measurements.append({"profile": profile, "operation": operation, "transport": transport,
                                     "requests": len(d.calls), "reports": reports, "outcome": result["outcome"]})
    return {"kind": "synthetic_request_counts", "seed": 19, "measurements": measurements}


def main():
    print(json.dumps(benchmark(), indent=2))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    main()
