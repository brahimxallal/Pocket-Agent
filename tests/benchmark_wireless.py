"""Measure the real stdio process against a synthetic TLS endpoint, never hardware."""
import argparse
import ctypes
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import queue
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wireless_fixture import fake_device


def process_usage(process):
    if sys.platform != "win32":
        return None, None
    from ctypes import wintypes
    class Memory(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [(name, ctypes.c_size_t) for name in (
            "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
            "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    handle = wintypes.HANDLE(int(process._handle))
    mem = Memory()
    mem.cb = ctypes.sizeof(mem)
    if not ctypes.windll.psapi.GetProcessMemoryInfo(handle, ctypes.byref(mem), mem.cb):
        raise OSError("Process memory query failed")
    times = [wintypes.FILETIME() for _ in range(4)]
    if not ctypes.windll.kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
        raise OSError("Process time query failed")
    cpu = sum((t.dwHighDateTime << 32) | t.dwLowDateTime for t in times[2:]) / 10_000_000
    return mem.WorkingSetSize, cpu


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--protocol", choices=("2026-07-28", "2025-11-25"), default="2026-07-28")
    args = ap.parse_args()
    if not 10 <= args.seconds <= 3600:
        ap.error("seconds must be 10..3600")
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="wireless-bench-", dir=root/".tmp") as tmp:
        with fake_device(tmp) as (url, token, ca, state, frame_bytes):
            # Windows venv python.exe is a small redirector. Measure the real
            # interpreter directly; this bridge needs only the standard library.
            interpreter = getattr(sys, "_base_executable", sys.executable)
            proc = subprocess.Popen([interpreter, str(root/"wireless_kvm/mcp.py"), "--url", url, "--token-file", str(token), "--ca-file", str(ca)],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            serial = 0
            responses = queue.Queue(maxsize=2)
            def read_responses():
                for line in proc.stdout:
                    responses.put(line)
                responses.put(None)
            threading.Thread(target=read_responses, daemon=True).start()
            def rpc(method, params=None):
                nonlocal serial
                serial += 1
                params = dict(params or {})
                if args.protocol == "2026-07-28":
                    params["_meta"] = {"io.modelcontextprotocol/protocolVersion": args.protocol,
                                       "io.modelcontextprotocol/clientCapabilities": {},
                                       "io.modelcontextprotocol/clientInfo": {"name": "synthetic-benchmark", "version": "1"}}
                proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": serial, "method": method, "params": params})+"\n")
                proc.stdin.flush()
                line = responses.get(timeout=10)
                if line is None:
                    raise RuntimeError("MCP process exited unexpectedly")
                return json.loads(line)
            if args.protocol == "2026-07-28":
                rpc("server/discover")
            else:
                rpc("initialize", {"protocolVersion": args.protocol})
            rpc("tools/call", {"name": "connect"})
            command_ms = []
            for i in range(20):
                t = time.monotonic()
                ack = rpc("tools/call", {"name": "move", "arguments": {"dx": 1, "dy": 0, "request_id": f"bench-{i}"}})
                if ack["result"].get("isError"):
                    raise RuntimeError("Synthetic control failed")
                command_ms.append((time.monotonic()-t)*1000)
            start = time.monotonic()
            latencies, ages, rss = [], [], []
            failures = 0
            _, cpu_start = process_usage(proc)
            count = 0
            try:
                while time.monotonic()-start < args.seconds:
                    t = time.monotonic()
                    reply = rpc("tools/call", {"name": "screenshot"})["result"]
                    if reply.get("isError"):
                        failures += 1
                    else:
                        count += 1
                        ages.append(json.loads(reply["content"][1]["text"])["age_upper_bound_ms"])
                    latencies.append((time.monotonic()-t)*1000)
                    memory, _ = process_usage(proc)
                    if memory:
                        rss.append(memory)
                    time.sleep(max(0, 0.1-(time.monotonic()-t)))
                elapsed = time.monotonic()-start
                _, cpu_end = process_usage(proc)
                result = {"kind": "synthetic TLS + real stdio MCP subprocess; NOT hardware", "protocol": args.protocol, "seconds": round(elapsed, 2),
                          "source": "1280x720 fixed synthetic JPEG, simulated 10 FPS clock", "frame_bytes": frame_bytes,
                          "frames": count, "fps": round(count/elapsed, 3), "errors": failures,
                          "request_latency_median_ms": round(statistics.median(latencies), 2),
                          "request_latency_p95_ms": round(sorted(latencies)[int(len(latencies)*.95)], 2),
                          "synthetic_command_median_ms": round(statistics.median(command_ms), 2),
                          "synthetic_command_max_ms": round(max(command_ms), 2),
                          "frame_age_upper_bound_max_ms": max(ages, default=None),
                          "rss_first_bytes": rss[0] if rss else None, "rss_last_bytes": rss[-1] if rss else None,
                          "rss_peak_bytes": max(rss, default=None),
                          "cpu_percent_one_core": round(100*(cpu_end-cpu_start)/elapsed, 2) if cpu_start is not None else None}
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(result, indent=2)+"\n")
                print(json.dumps(result, indent=2))
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


if __name__ == "__main__":
    main()
