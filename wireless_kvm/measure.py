"""Local video-only acceptance measurement; saves metrics, never screenshots or HID input."""
import argparse
import http.client
import json
from pathlib import Path
import statistics
import time

from wireless_kvm.bridge import Bridge, Device


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--url", required=True)
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--ca-file", required=True)
    ap.add_argument("--seconds", type=int, default=600)
    ap.add_argument("--fps", type=float, default=10)
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    if not 1 <= a.seconds <= 86400 or not 1 <= a.fps <= 30:
        ap.error("seconds must be 1..86400 and fps 1..30")
    b = Bridge(Device(a.url, a.token_file, a.ca_file))
    try:
        before = b.status()
        start, cpu_start = time.monotonic(), time.process_time()
        frames, failures, total_bytes, low_bytes, high_bytes = 0, 0, 0, None, 0
        # Bounded samples even for a day-long run. No screen bytes are retained.
        ages, latency = [], []
        while time.monotonic()-start < a.seconds:
            t = time.monotonic()
            try:
                frame = b.screenshot()
                n = len(frame["data"])*3//4 - frame["data"].count("=")
                frames += 1
                total_bytes += n
                low_bytes = min(low_bytes, n) if low_bytes is not None else n
                high_bytes = max(high_bytes, n)
                if len(ages) < 10000:
                    ages.append(frame["age_upper_bound_ms"])
                    latency.append((time.monotonic()-t)*1000)
                del frame
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                failures += 1
            time.sleep(max(0, 1/a.fps-(time.monotonic()-t)))
        elapsed = time.monotonic()-start
        try:
            after = b.status()
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            after = {"unavailable": True}
    finally:
        b.close()
    result = {"seconds": elapsed, "frames": frames, "fps": frames/elapsed, "unavailable_or_stale": failures,
              "frame_bytes_mean": total_bytes/frames if frames else None, "frame_bytes_min": low_bytes,
              "frame_bytes_max": high_bytes, "age_upper_bound_max_ms_first_10000": max(ages, default=None),
              "request_median_ms_first_10000": statistics.median(latency) if latency else None,
              "cpu_percent_one_core": 100*(time.process_time()-cpu_start)/elapsed,
              "before": before, "after": after,
              "limits": "No HID input. Frame age starts at completed S3 frame, not HDMI acquisition. Physical USB/network drops may exceed known counters."}
    a.output.parent.mkdir(parents=True, exist_ok=True)
    a.output.write_text(json.dumps(result, indent=2)+"\n")
    print(f"Saved metrics locally: {frames} frames, {frames/elapsed:.2f} FPS, {failures} unavailable/stale responses")


if __name__ == "__main__":
    main()
